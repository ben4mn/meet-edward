import { Fraunces } from "next/font/google";

import { KioskTouch } from "./os/KioskTouch";

// The hub's display face: a soft serif for the clock-side words — greetings, day
// names, aisle names — so the kitchen screen reads like something in a home
// rather than a dashboard. Body text stays Inter.
const fraunces = Fraunces({
  subsets: ["latin"],
  weight: ["400", "500"],
  display: "swap",
  variable: "--font-hub-display",
});

export default function HubLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className={fraunces.variable} style={{ display: "contents" }}>
      <KioskTouch />
      {children}
    </div>
  );
}
