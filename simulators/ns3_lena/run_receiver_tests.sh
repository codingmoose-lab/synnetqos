#!/bin/bash
# Compile and run the receiver test suite that comes with 5G-LENA.
#   bash simulators/ns3_lena/run_receiver_tests.sh ~/simulators/ns-3.48
set -eu
root="$1"
folder=$(mktemp -d)
trap 'rm -rf "$folder"' EXIT
library="$root/build/lib"
tests="$root/contrib/nr/test"
clang++ -std=c++23 -I"$root/build/include" "$root/utils/test-runner.cc" \
    "$tests/nr-test-rlc-um-rx.cc" "$tests/nr-test-entities.cc" \
    -L"$library" -Wl,-rpath,"$library" \
    -lns3.48-nr -lns3.48-core -lns3.48-network -lns3.48-internet -lns3.48-mobility \
    -o "$folder/receiver_tests"
"$folder/receiver_tests" --suite=nr-test-rlc-um-rx --verbose
