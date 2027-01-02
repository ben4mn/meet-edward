// The words of an act, shared by What I did's rows and the away sentence
//. Tiny on purpose: the away sentence is on /today's first load and
// didModel is not.

/** A push is a heads-up he sent: "Pushed you: dog food on the porch" →
 *  "Sent you a heads-up: dog food on the porch" (round 2 found "pushed you"
 *  read as jargon). Null for any other title. */
export function pushedAsHeadsUp(title: string): string | null {
  const m = /^Pushed you(, urgently)?: (.+)$/.exec(title);
  return m ? `Sent you ${m[1] ? "an urgent" : "a"} heads-up: ${m[2]}` : null;
}
