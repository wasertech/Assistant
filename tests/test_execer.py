import unittest
from assistant.execer import execute_user_input
from unittest.mock import patch
import io

class TestExecer(unittest.TestCase):
    def test_execute(self):
        test_cases = [
            ('print("Hello")', str(None)),  # Expecting None for print statements
            ('"Hello"', 'Hello'),
            ('type(True)', str(type(True))),
        ]

        for input_text, expected_output in test_cases:
            with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
                output = execute_user_input(input_text)
                printed_output = mock_stdout.getvalue()

            self.assertEqual(output, expected_output, f"Input: {input_text}, Expected: {expected_output}, Actual: {output}")

if __name__ == '__main__':
    unittest.main()
