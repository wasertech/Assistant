# Issues with Assistant

When you are in the root of this project (`.`) and user makes a remark about the behavior of the code. An issue should be filed immediately and systematically in this directory (`./.assistant/issues/`) as a markdown file.

All other markdown files in this directory are to be considered issues with the project that the user left for you to address.

## Issue handling

There should be no other mardown file. If you find one (except this one - `./.assistant/issues/README.md`), investiguate the issue and add a TODO in the code where apropriate, then use the `make TODO.md` command and finaly delete the mardown issue file. You are then free to report your findings back to the user and ready to start tackling it whenever they want. Repeat for every issue filed.

## Git Policy

This file should be part of the git commit tree. All other in this dir should be ignored.