# Sourced by run.sh and tools/powercut/run.sh: all of mygres as one C file, so
# that tests reach its static functions, with other paths for its files.
#   engine OUTPUT DB_ROOT
engine() {
  {
    echo "#define MYGRES_HOST 1"
    echo "#define DB_ROOT \"$2\""
    echo "#define IPC_PATH \"$2/ipc\""
    for f in user/mygres/*/*.c; do
      [ "$f" = user/mygres/bin/mygresd.c ] || echo "#include \"$PWD/$f\""
    done
  } > "$1"
}
