import { LandingNav } from "./LandingNav";
import { Hero } from "./home/Hero";
import { Film } from "./home/Film";
import { Day } from "./home/Day";
import { Decides } from "./home/Decides";
import { Whole, Included, Start } from "./home/Whole";
import FAQSection from "./FAQSection";
import { LandingFooter } from "./LandingFooter";

export function LandingPage() {
  return (
    <div className="home">
      <LandingNav />
      <main>
        <Hero />
        <Film />
        <Day />
        <Decides />
        <Whole />
        <Included />
        <Start />
        <FAQSection />
      </main>
      <LandingFooter />
    </div>
  );
}
