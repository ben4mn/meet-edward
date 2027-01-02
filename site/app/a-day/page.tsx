import type { Metadata } from "next";
import { LandingNav } from "@/components/LandingNav";
import { LandingFooter } from "@/components/LandingFooter";
import { Day } from "@/components/home/Day";
import { Whole } from "@/components/home/Whole";

const TITLE = "A day with Edward, start to finish";
const DESCRIPTION = "Seven moments from 7:12 am to 3:00 am: what Edward does when you ask, what he does when nobody does, and how the parts fit together.";

export const metadata: Metadata = {
  title: TITLE,
  description: DESCRIPTION,
  alternates: { canonical: "/a-day" },
  openGraph: { title: TITLE, description: DESCRIPTION, url: "/a-day", images: ["/og.png"] },
};

export default function ADayPage() {
  return (
    <div className="home">
      <LandingNav />
      <main>
        <Day />
        <Whole />
        <div className="go center">
          <a className="button" href="https://github.com/ben4mn/meet-edward">Get him on GitHub</a>
        </div>
      </main>
      <LandingFooter />
    </div>
  );
}
