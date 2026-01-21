#!/bin/bash

# INFO:
# this is just to test compile on dev machine.
# the cameras program should be compiled on the raspberry pi board for compatibility.

if [ ! -d "./cameras/build" ]; then
  cmake -S ./cameras -B ./cameras/build -G Ninja
fi

if [ ! -f "./compile_commands.json" ]; then
  ln -sf ./cameras/build/compile_commands.json ./compile_commands.json
fi

cmake --build ./cameras/build
