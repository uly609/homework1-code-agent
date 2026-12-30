"""Intentionally flawed sample used to demonstrate the homework code reviewer.

Do not use this example in production. It contains a few common review findings.
"""


def calculate(expression, history=[]):
    try:
        result = eval(expression)
        history.append(result)
        return result
    except:
        return None
