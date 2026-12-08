#!/bin/sh -p
# The host spawns this file with literal argv. Only run a script beside this launcher.
case "$0" in /*) ;; *) exit 0 ;; esac
[ "${1%/*}" = "${0%/*}" ] && [ -f "$1" ] && [ ! -L "$1" ] || exit 0

unset LD_PRELOAD LD_LIBRARY_PATH DYLD_INSERT_LIBRARIES DYLD_LIBRARY_PATH

for python in /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    # On macOS the system stub can prompt to install Command Line Tools.
    if [ "$python" = /usr/bin/python3 ] && [ -d /System/Library/CoreServices ] &&
       [ ! -x /Library/Developer/CommandLineTools/usr/bin/python3 ]; then
        continue
    fi
    if [ -x "$python" ]; then
        "$python" -I "$@" 2>/dev/null
        break
    fi
done
exit 0
