/* SPDX-License-Identifier: BSD-2-Clause */
/* Host control over real pinned TinyCC. Generated instructions are inspected
 * by the caller and never executed here. */
#define ONE_SOURCE 1
#include "libtcc.c"
#undef text_section
#undef data_section
#undef bss_section
#undef symtab_section
#undef malloc
#undef free
#include "development-cc-format.h"
#ifndef AETHER_CC_DATA_DELTA
#define AETHER_CC_DATA_DELTA 131072U
#endif
#include "development-cc-link.h"
#include "development-cc-archive.h"

static int link_files(int argc, char **argv)
{
    const unsigned char *bytes[8] = {0};
    size_t sizes[8];
    const char *names[8];
    int result = 3;
    if (argc < 3 || argc > 10) return 3;
    for (int i = 2; i < argc; ++i) {
        const char *base = strrchr(argv[i], '/');
        names[i - 2] = base ? base + 1 : argv[i];
        FILE *input = fopen(argv[i], "rb");
        unsigned char *raw = malloc(AETHER_CC_SLOT_BYTES + 1);
        bytes[i - 2] = raw;
        if (!input || !raw) { if (input) fclose(input); goto done; }
        sizes[i - 2] = fread(raw, 1, AETHER_CC_SLOT_BYTES + 1, input);
        int bad = ferror(input);
        if (fclose(input) || bad) goto done;
    }
    result = !strcmp(argv[1], "ar") ? aecc_archive(names, bytes, sizes, argc - 2) :
             !strcmp(argv[1], "inputs") ? aecc_link_inputs(names, bytes, sizes, argc - 2) :
             aether_cc_objects(bytes, sizes, argc - 2);
done:
    for (int i = 2; i < argc; ++i) free((void *)bytes[i - 2]);
    return result;
}
int main(int argc, char **argv)
{
    if (argc >= 2 && (!strcmp(argv[1], "link") || !strcmp(argv[1], "ar") ||
                      !strcmp(argv[1], "inputs"))) return link_files(argc, argv);
    if (argc != 2) return 3;
    TCCState *state = tcc_new();
    if (!state) return 3;
    state->nostdinc = 1; state->nostdlib = 1;
    if (tcc_set_output_type(state, TCC_OUTPUT_OBJ)) return 3;
    const char *name = argv[1];
    char chain[128];
    const char *source = "extern int puts(const char*); int main(void){puts(\"hi\");return 42;}";
    if (!strcmp(name, "named"))
        source = "int datum=1; int main(void){return ++datum;}";
    else if (!strcmp(name, "static"))
        source = "static int datum=1; int main(void){return ++datum;}";
    else if (!strcmp(name, "bss"))
        source = "static int datum; int main(void){return ++datum;}";
    else if (!strcmp(name, "common")) {
        tcc_set_options(state, "-fcommon");
        source = "int datum; int main(void){return ++datum;}";
    } else if (!strcmp(name, "text-object"))
        source = "int datum __attribute__((section(\".text\")))=1; int main(void){return datum;}";
    else if (!strcmp(name, "undefined"))
        source = "extern int unavailable(void); int main(void){return unavailable();}";
    else if (!strcmp(name, "missing")) source = "int helper(void){return 42;}";
    else if (!strcmp(name, "units")) source = "extern int helper(void); int main(void){return helper();}";
    else if (!strcmp(name, "object-main"))
        source = "extern int helper(void); extern int datum; static int local=2; int main(void){return helper()+datum+local;}";
    else if (!strcmp(name, "object-helper"))
        source = "int datum=39; static int local=1; int helper(void){return ++local;}";
    else if (!strcmp(name, "object-changed"))
        source = "int datum=40; static int local=1; int helper(void){return ++local;}";
    else if (!strcmp(name, "object-ar-main"))
        source = "extern int first(void); int main(void){return first();}";
    else if (!strcmp(name, "object-ar-first"))
        source = "extern int second(void); int first(void){return second()+1;}";
    else if (!strcmp(name, "object-ar-second"))
        source = "int second(void){return 41;}";
    else if (!strcmp(name, "object-ar-unused"))
        source = "extern int unavailable(void); int main(void){return unavailable();}";
    else if (!strcmp(name, "object-ar-chain-root"))
        source = "extern int n0(void); int main(void){return n0();}";
    else if (strlen(name) == 16 && !strncmp(name, "object-ar-chain", 15) &&
             name[15] >= '0' && name[15] <= '7') {
        int n = name[15] - '0';
        if (n == 7) snprintf(chain, sizeof chain, "int n%d(void){return 42;}", n);
        else snprintf(chain, sizeof chain, "extern int n%d(void); int n%d(void){return n%d();}", n + 1, n, n + 1);
        source = chain;
    } else if (!strcmp(name, "object-ar-big"))
        source = "char storage[3000]={1}; int helper(void){return storage[0];}";
    else if (!strcmp(name, "object-bss"))
        source = "int datum; static char storage[4097]; int helper(void){return ++storage[4096];}";
    else if (!strcmp(name, "object-common")) {
        tcc_set_options(state, "-fcommon");
        source = "int datum; int helper(void){return ++datum;}";
    } else if (!strcmp(name, "object-common-main")) {
        tcc_set_options(state, "-fcommon");
        source = "int datum; extern int helper(void); int main(void){return helper()+datum;}";
    } else if (!strcmp(name, "object-strong-main"))
        source = "int datum=40; extern int helper(void); int main(void){return helper()+datum;}";
    else if (!strcmp(name, "large"))
        source = "char data[6000]={1}; int main(void){return ++data[5999]+data[0];}";
    else if (!strcmp(name, "bss-limit"))
        source = "char data[65535]; int main(void){return ++data[65534];}";
    else if (!strcmp(name, "bss-overflow"))
        source = "char data[65536]; int main(void){return ++data[65535];}";
    else if (!strcmp(name, "absolute"))
        source = "int datum; int *pointer=&datum; int main(void){return *pointer;}";
    else if (!strcmp(name, "overaligned"))
        source = "int datum __attribute__((aligned(32))); int main(void){return datum;}";
    if (tcc_compile_string(state, source)) return 3;
    if (!strcmp(name, "units") && tcc_compile_string(state, "int helper(void){return 43;}")) return 3;
    Section *text = state->text_section, *table = state->symtab_section;
    ElfW_Rel *rel = text->reloc ? (ElfW_Rel *)text->reloc->data : NULL;
    if (!strcmp(name, "offset")) rel->r_offset = text->data_offset - 3;
    else if (!strcmp(name, "symbol"))
        rel->r_info = ELFW(R_INFO)(table->data_offset / sizeof(ElfW(Sym)), R_X86_64_PC32);
    else if (!strcmp(name, "type")) rel->r_info = ELFW(R_INFO)(ELFW(R_SYM)(rel->r_info), R_X86_64_64);
    else if (!strcmp(name, "addend")) rel->r_addend = INT64_MAX;
    else if (!strcmp(name, "relocation-size")) --text->reloc->data_offset;
    else if (!strcmp(name, "table-size")) --table->data_offset;
    else if (!strcmp(name, "string")) ((ElfW(Sym) *)table->data)[1].st_name = table->link->data_offset;
    else if (!strcmp(name, "length")) text->data_offset = AETHER_CC_SLOT_BYTES;
    else if (!strcmp(name, "literal")) {
        for (size_t i = 1; i < table->data_offset / sizeof(ElfW(Sym)); ++i) {
            ElfW(Sym) *symbol = (ElfW(Sym) *)table->data + i;
            if (symbol->st_shndx == state->data_section->sh_num) symbol->st_size = state->data_section->data_offset + 1;
        }
    }
    int result = !strncmp(name, "object-", 7) ? aether_cc_object(state) : aether_cc_link(state);
    tcc_delete(state);
    return result;
}
