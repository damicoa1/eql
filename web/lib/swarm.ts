// POSIX single-quoted argument. Keep user questions separate from options, even
// when they start with "--". The website never executes the resulting string.
export function swarmCommand(question: string, limit: number, plan: boolean) {
  const text = question.trim().replace(/\s+/gu, " ");
  if (
    !text ||
    text.length > 360 ||
    /[\p{Cc}\p{Bidi_Control}]/u.test(text) ||
    ![2, 3, 5, 8].includes(limit)
  )
    return "";
  const quoted = "'" + text.replaceAll("'", "'\\''") + "'";
  return (
    "eql investigate --swarm adaptive --agents " +
    limit +
    (plan ? " --plan" : " --usage") +
    " -- " +
    quoted
  );
}
