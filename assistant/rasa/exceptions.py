
class InvalidMessengerError(Exception):
    def __init__(self, messenger, user, message=None):
        self.messenger = messenger
        self.user = user
        self.message = message or f"Messenger: {messenger} is neither [agent, assistant] or [user, {user}]"
        super().__init__(self.message)
