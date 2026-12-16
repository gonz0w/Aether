# SPDX-License-Identifier: BSD-2-Clause
# This read-only startup belongs to the explicit development image.
zmodload -F zsh/files b:zf_mv b:zf_rm
alias mv=zf_mv rm=zf_rm
pkg() {
    local result operation package
    if (( $# < 1 || $# > 2 )); then
        print -u2 -r -- 'usage: pkg import|list|verify [bytecount|wc|toybox-dev|make]'
        return 64
    fi
    operation=$1
    package=${2-bytecount}
    case $operation in
        import|list|verify) ;;
        *) return 64 ;;
    esac
    case $package in
        bytecount|wc|toybox-dev|make) ;;
        *) return 64 ;;
    esac
    if [[ $operation == list && $# == 1 ]]; then
        local descriptor result_status
        exec {descriptor}< /dev/pkg/list || return $?
        IFS= read -r -u "$descriptor" -d '' result
        result_status=$?
        exec {descriptor}<&- || return $?
        (( result_status <= 1 )) || return $result_status
        print -rn -- "$result"
        return 0
    fi
    if [[ $package == wc || $package == toybox-dev || $package == make ]]; then
        IFS= read -r result < /dev/pkg/$package/$operation || return $?
    elif [[ $operation == list ]]; then
        IFS= read -r result < /dev/pkg/bytecount/list || return $?
    else
        IFS= read -r result < /dev/pkg/$operation || return $?
    fi
    print -r -- "$result"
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
