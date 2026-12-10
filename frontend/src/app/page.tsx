import Link from "next/link";

// The real hop is the redirect in next.config. This page only renders if that
// redirect does not run; it must not call redirect(), which Next.js 16 reports
// as an instant-navigation failure.
export default function Home() {
  return (
    <main className="flex h-full items-center justify-center">
      <Link href="/analyst" className="text-sm text-primary underline-offset-4 hover:underline">
        Open the analyst
      </Link>
    </main>
  );
}
