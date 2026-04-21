# Load Assistant
xontrib load assistant

# valid code still compiles
# echo "Hello, Assistant." | assistant

# But no more syntax errors!
# What time is it?

# You can also mix
# valid code and natural language

# def f(x: str = ""):
#     if not x:
#         return "Nothing was said."
#     message = ?(x)
#     return f"You said: {x}\nI replied: {message}"

# y = f("What's up?")
# print(y)

# r = ?() # this forces generation from an empty user message
print("Say something to Assistant.")
r = ?(input("? "))
r??