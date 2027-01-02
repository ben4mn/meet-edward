import { LandingNav } from "../../components/LandingNav";
import { LandingFooter } from "../../components/LandingFooter";
import { DocsSidebar } from "../../components/docs/DocsSidebar";
import { DocsBreadcrumbJsonLd } from "../../components/docs/DocsBreadcrumbJsonLd";

export const metadata = {
  title: "Docs — Edward",
  description: "Documentation for Edward, the open-source AI assistant with long-term memory.",
};

export default function DocsLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="home reading">
      <DocsBreadcrumbJsonLd />
      <LandingNav />
      <div className="docs">
        <DocsSidebar />
        <main>{children}</main>
      </div>
      <LandingFooter />
    </div>
  );
}
