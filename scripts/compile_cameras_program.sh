#!/bin/bash

# INFO:
# this is just to test compile on dev machine.
# the cameras program should be compiled on the raspberry pi board for compatibility.

# TODO:
#
# if cameras/build does not exist:
#   $ cmake -S ./cameras -B ./cameras/build -G Ninja
#
# if {root_project}/compile_commands.json does not exist:
#   $ ln -sf ./cameras/build/compile_commands.json {root_project}/compile_commands.json
#
# $ cmake --build ./cameras/build
