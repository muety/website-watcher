#!/bin/bash

# ---------------------------------------------------
# A bash script to watch multiple URLs at once, based
# on a simple JSON config file.
# Can also be used in a CRON job.
#
# Prerequisites:
# --------------
# - jq and bc must be installed
#   - Debian / Ubuntu: apt install jq bc
#   - Fedora / RHEL: dnf install jq bc
# - watcher.py must be executable
#   - chmod +x watcher.py
# - batch.sh must be executable
#   - chmod +x batch.sh
#
# Example Usage:
# --------------
# ./batch.sh example/many.json --adapter stdout
# ---------------------------------------------------

jobs="$(jq -c '.[]' "$1")"
total=$(jq length "$1")
cur=1

# https://unix.stackexchange.com/a/9789
while IFS= read -r job; do
    url=$(jq -r '.url' <<< "$job")
    tolerance=$(jq -r '.tolerance' <<< "$job")
    xpath=$(jq -r '.xpath' <<< "$job")

    if [ "$url" == "null" ]; then
        echo "Error: URL parameter missing for job $cur of $total"
        exit 1
    fi

    if [ "$tolerance" == "null" ]; then
        echo "Error: Tolerance parameter missing for job $cur of $total"
        exit 1
    fi

    if [ "$xpath" == "null" ]; then
        echo "Error: XPATH missing for job $cur of $total (just set it to '/' to watch whole document)"
        exit 1
    fi

    # Keep supporting legacy strings, but preserve each XPath in a JSON array verbatim.
    if ! ignore=$(jq -ce '.ignore |
        if type == "string" then [splits("[;[:space:]]+") | select(length > 0)] else . end |
        select(type == "array") |
        select(all(.[]; type == "string" and test("[^[:space:]]") and index("\u0000") == null))' <<< "$job"); then
        echo "Error: Expected an ignore string or an array of XPath expressions for job $cur of $total"
        exit 1
    fi
    ignore_args=()
    while IFS= read -r -d '' expression; do
        ignore_args+=(-i "$expression")
    done < <(jq -j '.[] | ., "\u0000"' <<< "$ignore")

    echo "[$cur/$total] Watching $url."

    start=`date +%s.%N`
    ./watcher.py -u "$url" -t "$tolerance" -x "$xpath" "${ignore_args[@]}" "${@:2}"
    end=`date +%s.%N`

    echo "[$cur/$total] Took $(echo $end-$start | bc) seconds."
    echo ""

    cur=$((cur+1))
done < <(printf '%s\n' "$jobs")

