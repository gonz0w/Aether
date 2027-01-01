# SPDX-License-Identifier: BSD-2-Clause
"""Bounded import ABD predicate, source isolation and compiled size controls."""
from pathlib import Path
import ast
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from r1_openzfs_overlays import import_linear_abd

ORIGINAL = '''boolean_t
abd_size_alloc_linear(size_t size)
{
\treturn (size < ABD_SCATTER_MIN_SIZE);
}'''


class ImportBuffers(unittest.TestCase):
    def test_actual_selected_predicate_at_and_across_both_thresholds(self):
        for selected in (False, True):
            body = import_linear_abd(ORIGINAL) if selected else ORIGINAL
            source = '''#include <stddef.h>
#include <stdint.h>
typedef int boolean_t;
#define ABD_SCATTER_MIN_SIZE 1536
''' + body + '''
int main(void) {
    const size_t sizes[] = {0, 1, 512, 1535, 1536, 4096,
                           131071, 131072, 131073, 262144, SIZE_MAX};
    for (unsigned i = 0; i < sizeof(sizes) / sizeof(sizes[0]); ++i) {
        int expected = SELECTED ? sizes[i] <= 131072 : sizes[i] < 1536;
        if (abd_size_alloc_linear(sizes[i]) != expected)
            return 1;
    }
    return 0;
}
'''.replace('SELECTED', str(int(selected)))
            with self.subTest(selected=selected), tempfile.TemporaryDirectory(
                    prefix='aether-import-abd-') as directory:
                work = Path(directory)
                (work / 'probe.c').write_text(source)
                result = subprocess.run(['clang', '-std=c17', '-O2', '-Wall',
                    '-Wextra', '-Werror', str(work / 'probe.c'), '-o', str(work / 'probe')],
                    capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(subprocess.run([str(work / 'probe')], timeout=5).returncode, 0)

    def test_only_pinned_predicate_changes_without_shifting_source_lines(self):
        prefix = '/* retained prefix */\n'
        suffix = '\nvoid abd_init(void) { keep_explicit_zero_scatter(); }\n'
        source = prefix + ORIGINAL + suffix
        changed = import_linear_abd(source)
        self.assertEqual(changed.count('\n'), source.count('\n'))
        self.assertEqual(changed.replace(import_linear_abd(ORIGINAL), ORIGINAL), source)
        for bad in ('', source + ORIGINAL, source.replace('size <', 'size <=')):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'predicate context'):
                import_linear_abd(bad)

    def test_engine_render_gate_selects_install_and_phase_four_import(self):
        tree = ast.parse((ROOT / 'scripts/r1_openzfs_engine.py').read_text())
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Name) and node.func.id == 'render']
        self.assertEqual(len(calls), 1)
        gate = next(item.value for item in calls[0].keywords
                    if item.arg == 'linear_import_buffers')
        expression = compile(ast.Expression(gate), '<actual engine render gate>', 'eval')
        for role in (None, 'import-seed-first', 'import-seed-tools', 'import-seed-inputs',
                     'import', 'import-list', 'import-files', 'import-verify', 'import-run'):
            for install in (False, True):
                context = {'import_role': role, 'install': install}
                self.assertEqual(eval(expression, {}, context), install or role == 'import')


if __name__ == '__main__':
    unittest.main()
