import { LandingNav } from "./LandingNav";
import { Hero } from "./home/Hero";
import { Film } from "./home/Film";
import { Scenes } from "./home/Scenes";
import { Everywhere } from "./home/Everywhere";
import { Clips } from "./home/Clips";
import { Included } from "./home/Whole";
import { Start } from "./home/Start";
import FAQSection from "./FAQSection";
import { LandingFooter } from "./LandingFooter";

export function LandingPage() {
  return (
    <div className="home">
      <LandingNav />
      <main>
        <Hero />
        <Film />
        <Scenes />
        <Everywhere />
        <Clips />
        <div className="sheet">
          <Included />
          <FAQSection />
        </div>
        <Start />
      </main>
      <LandingFooter />
    </div>
  );
}
