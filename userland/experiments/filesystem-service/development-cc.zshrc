# SPDX-License-Identifier: BSD-2-Clause
# This read-only startup belongs to the explicit development image.
zmodload -F zsh/files b:zf_mv b:zf_rm b:zf_mkdir
alias mv=zf_mv rm=zf_rm mkdir=zf_mkdir
pkg() {
    local result operation package input
    local -a grants
    if [[ $1 == run ]]; then
        (( $# >= 2 && $# <= 9 )) || return 64
        shift
        if [[ $1 == --read ]]; then
            (( $# >= 3 )) || return 64
            grants=(--read "$2")
            shift 2
        else
            if [[ $1 == --read=* ]]; then
                grants+=("$1")
                shift
            fi
            if [[ $1 == --create=* ]]; then
                grants+=("$1")
                shift
            fi
        fi
        (( $# >= 1 )) || return 64
        package=$1
        shift
        /bin/run "${grants[@]}" "@$package" "$@"
        return $?
    fi
    if (( $# < 1 || $# > 2 )); then
        print -u2 -r -- 'usage: pkg import|list|verify [name], pkg install|remove|recover name, pkg run [--read=a,b] [--create=x,y,z] name [args]'
        return 64
    fi
    operation=$1
    package=${2-bytecount}
    if [[ $operation == remove || $operation == recover ]]; then
        if (( $# != 2 )) || [[ $package != [a-z]* || $package == *[^a-z0-9-]* || ${#package} -gt 24 ]]; then
            print -u2 -r -- "usage: pkg $operation name"
            return 64
        fi
        if [[ $operation == remove ]]; then
            IFS= read -r result < "/dev/pkg/remove/$package" && [[ $result == pending ]] || return 1
        fi
        if ! IFS= read -r result < "/dev/pkg/recover/$package" || [[ $result != removed ]]; then
            print -u2 -r -- "pkg: removal unconfirmed. Check pkg list before recovery."
            return 1
        fi
        print -r -- "$result $package local"
        return $?
    fi
    if [[ $operation == install || ( $operation == verify && $package != bytecount && $package != wc && $package != make ) ]]; then
        (( $# == 2 )) || return 64
        [[ -n $package && $package != *[^a-z0-9-]* ]] || return 64
        IFS= read -r result < "/dev/pkg/$operation/$package" || return $?
        print -r -- "$result $package local"
        return 0
    fi
    case $operation in
        import|list|verify) ;;
        *) return 64 ;;
    esac
    case $package in
        bytecount|wc|make) ;;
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
    if [[ $package == wc || $package == make ]]; then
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
