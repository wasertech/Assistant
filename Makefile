.PHONY: env build install

build:
	@echo "Assistant is compiling"
	@cython -3 assistant.py --embed
	@gcc -Os -I /usr/include/python3.9 -o assistant assistant.c -lpython3.9 -lpthread -lm -lutil -ldl
	@clear
	@echo "Assistant has been compiled"

install:
	@python setup.py install
	@echo "Copying binary file."
	@cp ./assistant /usr/bin/assistant

