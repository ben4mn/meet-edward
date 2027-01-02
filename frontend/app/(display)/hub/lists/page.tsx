import { redirect } from "next/navigation";

// An app on the kitchen's home screen now; the old address still answers.
export default function Page() {
  redirect("/hub?app=groceries");
}
