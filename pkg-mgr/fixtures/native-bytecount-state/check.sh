# SPDX-License-Identifier: BSD-2-Clause
awk -v mode=record -v expected=bytecount -f /pkg/state-schema.awk /pkg/package.tsv || exit "$?"
awk -v mode=list -v query= -f /pkg/state-views.awk /pkg/database || exit "$?"
exit 0
