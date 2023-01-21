import os, sys

from assistant import HOME, __assistant_version__, __version__

def enable_service_now(version: bool = False):
    if not os.path.isfile("/usr/lib/systemd/user/assistant.listen.service"):
        print("No listen service present.")
        print("To download it type:")
        print("    wget https://gitlab.com/waser-technologies/technologies/assistant/-/raw/main/assistant.listen.service.example")
        print("    mv assistant.listen.service.example /usr/lib/systemd/user/assistant.listen.service")
        #sys.exit(1)
    if not any([
        os.path.exists(f"{HOME}/.config/systemd/user/default.target.wants/assistant.listen.service"),
        os.path.exists("/usr/lib/systemd/user/default.target.wants/assistant.listen.service"),
    ]):
        if version:
                from prompt_toolkit import print_formatted_text
                from assistant.rasa import nlp
                from assistant.strformat_utils import get_ftext_banner
                from assistant.as_client import nlp_intent_hello_version
                
                xonsh_version = "/".join(("xonsh", __version__))
                version = "#".join(("assistant", __assistant_version__))
                rasa_version = nlp_intent_hello_version()
                print_formatted_text(get_ftext_banner())
                if rasa_version:
                    print(rasa_version)
                print(xonsh_version)
                print(version)
                print()
                print(f"Copyright © {str(date.today().year)}, Danny Waser")
                sys.exit()
        print("Listen STT service for Assistant is disabled.")
        print("To enable it type:")
        print(f"systemctl --user enable --now dmt listen assistant")
        print(f"systemctl --user enable --now assistant.listen")
        #sys.exit(1)


if __name__ == '__main__':
    from assistant.listen.main import main
    try:
        main()
    except KeyboardInterrupt:
        exit(1)
