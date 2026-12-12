function straight() {
  // complexity 1, nesting 0
  return 1;
}

function branches(a, b) {
  // 1 + if + else-if = 3, nesting 1 (else-if is not deeper)
  if (a) {
    return 1;
  } else if (b) {
    return 2;
  } else {
    return 3;
  }
}

function loops(items) {
  // 1 + for-of + while + do + for = 5, nesting 2
  for (const item of items) {
    while (item.next) {
      item.advance();
    }
  }
  do {
    items.pop();
  } while (items.length);
  for (let i = 0; i < 3; i++) {}
}

function logic(a, b, c) {
  // 1 + && + || + ?? + ternary = 5
  return a && b || (c ?? (a ? b : c));
}

function choose(kind) {
  // 1 + two cases (default is not counted) + catch = 4, nesting 1
  switch (kind) {
    case "a":
      return 1;
    case "b":
      return 2;
    default:
      return 0;
  }
  try {
    risky();
  } catch (error) {
    report(error);
  }
}

function callbacks(list) {
  // 1 + the callback's if = 2: anonymous functions count toward their enclosing function
  return list.map((item) => {
    if (item) {
      return item;
    }
    return null;
  });
}
