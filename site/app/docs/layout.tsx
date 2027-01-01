import { DocsSidebar } from "../../components/docs/DocsSidebar";
import { DocsBreadcrumbJsonLd } from "../../components/docs/DocsBreadcrumbJsonLd";

export const metadata = {
  title: "Docs — Edward",
  description: "Documentation for Edward, the open-source AI assistant with long-term memory.",
};

export default function DocsLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-screen bg-[#f5fafd] text-[#0f2a3a] flex">
      <DocsBreadcrumbJsonLd />
      <DocsSidebar />
      <main className="flex-1 min-w-0 lg:pl-0">{children}</main>
    </div>
  );
}
