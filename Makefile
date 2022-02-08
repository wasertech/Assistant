.PHONY: env build install

build:
	@echo "Assistant is compiling"
	@cython -3 assistant.py --embed
	@gcc -Os -I /usr/include/python3.10 -o assistant assistant.c -lpython3.10 -lpthread -lm -lutil -ldl
	@clear
	@echo "Assistant has been compiled"

install:
	@echo "Copying binary file."
	@sudo cp ./assistant /usr/bin/assistant

