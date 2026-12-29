export function smoothEpochPath(coordinates) {
  if (!coordinates.length) return "";
  const format = (point) => point.map((value) => value.toFixed(2)).join(",");
  if (coordinates.length === 1) return `M${format(coordinates[0])}`;
  const slopes = coordinates.slice(1).map(([x, y], index) =>
    (y - coordinates[index][1]) / (x - coordinates[index][0]));
  const tangent = coordinates.map((_, index) => {
    if (index === 0) return slopes[0];
    if (index === slopes.length) return slopes.at(-1);
    const left = slopes[index - 1], right = slopes[index];
    return left * right <= 0 ? 0 : 2 / (1 / left + 1 / right);
  });

  let path = `M${format(coordinates[0])}`;
  for (let index = 1; index < coordinates.length; index += 1) {
    const [x0, y0] = coordinates[index - 1];
    const [x1, y1] = coordinates[index];
    const third = (x1 - x0) / 3;
    const first = [x0 + third, y0 + third * tangent[index - 1]];
    const second = [x1 - third, y1 - third * tangent[index]];
    path += `C${format(first)} ${format(second)} ${format(coordinates[index])}`;
  }
  return path;
}

export function sampleProgress(samples, frames, cursor) {
  const current = frames[cursor];
  const previous = frames[cursor - 1];
  const items = samples.map((sample, index) => {
    const prediction = current.predictions[index];
    const prior = previous?.predictions[index];
    const firstCorrect = frames.findIndex((frame) => frame.predictions[index].label === sample.label);
    const correct = prediction.label === sample.label;
    const wasCorrect = prior?.label === sample.label;
    return {
      ...sample, prediction, prior, correct, firstCorrect,
      fixed: Boolean(prior && correct && !wasCorrect),
      regressed: Boolean(prior && !correct && wasCorrect),
    };
  });
  const followed = items.find((item) => item.fixed) ||
    items.reduce((latest, item) => item.firstCorrect <= cursor && item.firstCorrect > latest.firstCorrect ? item : latest,
      items.find((item) => item.firstCorrect === 0) ?? {firstCorrect: -1});
  return {
    items,
    focus: followed.img_id ? followed : items[0],
    correct: items.filter((item) => item.correct).length,
    cumulative: items.filter((item) => item.firstCorrect >= 0 && item.firstCorrect <= cursor).length,
    fixed: items.filter((item) => item.fixed).length,
    regressed: items.filter((item) => item.regressed).length,
  };
}

export function summarizeValidation(matrix) {
  if (!matrix?.length) return null;
  const actual = matrix.map((row) => row.reduce((sum, count) => sum + count, 0));
  const predicted = actual.map((_, column) => matrix.reduce((sum, row) => sum + row[column], 0));
  const diagonal = matrix.map((row, index) => row[index]);
  const total = actual.reduce((sum, count) => sum + count, 0);
  if (!total) return null;
  const recalls = diagonal.flatMap((count, index) => actual[index] ? [count / actual[index]] : []);
  const f1 = diagonal.map((count, index) => {
    const observations = actual[index] + predicted[index];
    return observations ? 2 * count / observations : 0;
  });
  return {
    total, accuracy: diagonal.reduce((sum, count) => sum + count, 0) / total,
    balancedAccuracy: recalls.reduce((sum, value) => sum + value, 0) / recalls.length,
    macroF1: f1.reduce((sum, value) => sum + value, 0) / f1.length, f1,
  };
}
