import Link from "next/link";
import { Mark } from "@/components/Mark";

export default function NotFound() {
  return (
    <main className="lost-page">
      <div className="lost-in">
        <Mark size={40} />
        <h1>This page is not on the chart</h1>
        <p>The address may be mistyped, or the course or paper it pointed to has been deleted.</p>
        <div className="row gap-12 wrap">
          <Link href="/courses" className="btn">Go to your courses</Link>
          <Link href="/" className="btn quiet">Lectrace home</Link>
        </div>
      </div>
    </main>
  );
}
