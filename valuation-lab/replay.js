function replay(data, count, feeBps) {
  const size = data.securities.length;
  const total = values => values.reduce((sum, value) => sum + value, 0);
  const charge = feeBps / 10000;
  const impactScale = feeBps / 25;
  let previous = Array(size).fill(0);
  let nav = 1;
  let high = 1;
  let drawdown = 0;
  const months = data.months.map((month, period) => {
    const ranked = month.score.map((score, index) => ({score, index}))
      .filter(row => row.score !== null)
      .sort((a, b) => b.score - a.score || a.index - b.index);
    const selected = count === size ? null : ranked.slice(0, count);
    const target = Array(size).fill(selected ? 0 : 1 / size);
    if (selected) selected.forEach(row => { target[row.index] = 1 / count; });
    const delta = target.map((weight, i) => month.canTrade[i] === "1" ? weight - previous[i] : 0);
    const cost = (trade, i) => charge * Math.abs(trade) + impactScale * month.impact[i] * Math.abs(trade) ** 1.5;
    const plan = fill => {
      const trades = delta.map(change => change > 0 ? change * fill : change);
      return {weights: previous.map((weight, i) => weight + trades[i]), fee: total(trades.map(cost))};
    };
    let low = 0, highFill = 1;
    for (let step = 0; step < 48; step++) {
      const fill = (low + highFill) / 2;
      const order = plan(fill);
      if (total(order.weights) + order.fee > 1) highFill = fill;
      else low = fill;
    }
    const {weights, fee} = plan(low);
    const ending = weights.map((weight, i) => weight * (1 + month.returns[i]));
    const closeFee = period === data.months.length - 1
      ? total(ending.map((value, i) => month.canClose[i] === "1" ? cost(value, i) : 0))
      : 0;
    const net = total(weights.map((weight, i) => weight * month.returns[i])) - fee - closeFee;
    previous = ending.map(value => value / (1 + net));
    nav *= 1 + net;
    high = Math.max(high, nav);
    drawdown = Math.min(drawdown, nav / high - 1);
    return {date: month.date, end: month.end, net, nav, fee: fee + closeFee,
      picks: selected?.map(row => ({name: data.securities[row.index][1], code: data.securities[row.index][0],
        score: row.score, weight: weights[row.index], realized: month.returns[row.index]})) ?? []};
  });
  return {net: nav - 1, drawdown, months};
}
if (typeof module !== "undefined") module.exports = {replay};
