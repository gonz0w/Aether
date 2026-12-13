# SPDX-License-Identifier: BSD-2-Clause
# This read-only startup belongs to the explicit development image.
zmodload -F zsh/files b:zf_mv b:zf_rm
alias mv=zf_mv rm=zf_rm
pkg() {
    local result
    if (( $# != 1 )); then
        print -u2 -r -- 'usage: pkg import|list|verify'
        return 64
    fi
    case $1 in
        import|list|verify)
            IFS= read -r result < /dev/pkg/$1 || return $?
            print -r -- "$result"
            ;;
        *)
            print -u2 -r -- 'usage: pkg import|list|verify'
            return 64
            ;;
    esac
}
# Bounded text-file display preserves trailing LF and avoids a helper process.
cat() {
    local content descriptor result
    (( $# == 1 )) || return 64
    exec {descriptor}< "$1" || return $?
    IFS= read -r -u "$descriptor" -d '' content
    result=$?
    exec {descriptor}<&- || return $?
    (( result <= 1 )) || return $result
    print -rn -- "$content"
}
