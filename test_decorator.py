from prompt_toolkit.key_binding import KeyBindings

def my_func():
    pass

def load_bindings(ptk_bindings):
    key_bindings = KeyBindings()
    handle = keyint_bindings.add # Wait, I'll use a real name
    return key_bindings

# This will fail if handle is not global
@handle
def test():
    print("test")

if __name__ == "__main__":
    print("Imported successfully")
