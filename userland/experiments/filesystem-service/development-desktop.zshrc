# SPDX-License-Identifier: BSD-2-Clause
# The private open returns when the terminal slave is ready or cleanup finishes.
# Fresh graphical shells get their own canonical PTY and conservative renderer.
if [[ $TERM == dumb ]]; then
    unsetopt zle
    # Treat the preference as data. Only a fixed prompt may be expanded.
    if [[ -f /home/desktop-prompt ]] &&
        IFS= read -r _aether_prompt < /home/desktop-prompt &&
        [[ $_aether_prompt == workdir ]]; then
        PS1='[%/] Zsh> '
    fi
    unset _aether_prompt
fi
_aether_desktop_prompt() {
    local desktop_state
    [[ -n ${_aether_serial_term+x} ]] || return 0
    IFS= read -r desktop_state < /dev/desktop-status || return 1
    if [[ $desktop_state == 0 ]]; then
        # A separate PTY leaves serial settings intact. Reassigning TERM
        # would force Zsh to reload terminfo on the way back to the prompt.
        [[ $TERM == $_aether_serial_term ]] || export TERM=$_aether_serial_term
        if [[ $options[zle] != $_aether_serial_zle ]]; then
            if [[ $_aether_serial_zle == on ]]; then
                setopt zle
            else
                unsetopt zle
            fi
        fi
        unset _aether_serial_term _aether_serial_zle
    fi
}
precmd_functions+=(_aether_desktop_prompt)
desktop() {
    local desktop_result
    if (( $# )); then
        print -u2 -r -- 'usage: desktop'
        return 64
    fi
    if [[ -z ${_aether_serial_term+x} ]]; then
        typeset -g _aether_serial_term=$TERM _aether_serial_zle=$options[zle]
    fi
    IFS= read -r desktop_result < /dev/desktop || return 1
    case $desktop_result in
        2) export TERM=dumb; unsetopt zle; return 0 ;;
        0|1|130) _aether_desktop_prompt; return $desktop_result ;;
        *) return 1 ;;
    esac
}
