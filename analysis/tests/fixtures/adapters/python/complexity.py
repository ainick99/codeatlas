def straight():  # complexity 1, nesting 0
    return 1


def branches(a, b):  # 1 + if + elif = 3, nesting 1 (elif is not deeper)
    if a:
        return 1
    elif b:
        return 2
    else:
        return 3


def loops(items):  # 1 + for + while = 3, nesting 2
    for item in items:
        while item:
            item -= 1
    else:
        pass


def boolean(a, b, c):  # 1 + and + or = 3
    return a and b or c


def handlers():  # 1 + two except clauses = 3, nesting 1
    try:
        pass
    except ValueError:
        pass
    except (TypeError, KeyError):
        pass
    finally:
        pass


def comprehension(rows):  # 1 + for + if + if + for = 5
    return [x for row in rows if row if len(row) > 1 for x in row]


def conditional_expression(a):  # 1 + if-expression = 2
    return 1 if a else 2


def matching(command):  # 1 + two refutable cases = 3 (a bare capture is irrefutable), nesting 1
    match command:
        case "go":
            return 1
        case [x, y] if x > y:
            return 2
        case other:
            return 3


def nested(a):  # 1 + if + if + the lambda's if-expression = 4, nesting 2
    if a:
        if a > 1:
            pass
    key = lambda v: v if v else 0
    return key


def outer():  # 1 + if = 2: inner is measured on its own
    if True:
        pass

    def inner(b):  # 1 + if = 2
        if b:
            pass

    return inner
