const { add } = require("./utils/math");
const lodash = require("lodash");

function legacyTotal(values) {
  return values.reduce((sum, value) => add(sum, value), 0);
}

module.exports = { legacyTotal, lodash };
