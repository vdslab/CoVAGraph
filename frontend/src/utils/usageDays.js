export const localDateKey = (date) => {
  const pad = (n) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
};

// Every calendar day from the start of the period (or the first recorded day)
// to its end (exclusive; today when open), with zero-usage days filled in so bar spacing is true to time.
export const fillDays = (byDay, since, until) => {
  const known = new Map(byDay.map((day) => [day.date, day]));
  const first = since ? new Date(since) : (byDay[0] ? new Date(`${byDay[0].date}T00:00:00`) : null);
  if (!first) return [];
  const cursor = new Date(first.getFullYear(), first.getMonth(), first.getDate());
  const now = new Date();
  const last = until ? new Date(Math.min(new Date(until) - 1, now)) : now;
  const days = [];
  while (cursor <= last) {
    const key = localDateKey(cursor);
    days.push(known.get(key) || {
      date: key, input_tokens: 0, output_tokens: 0, estimated_cost_usd: 0,
      unpriced_count: 0, task_count: 0,
    });
    cursor.setDate(cursor.getDate() + 1);
  }
  return days;
};
