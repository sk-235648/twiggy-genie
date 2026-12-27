import { Wordmark } from "@/components/logo";

export default function Page() {
  return (
    <main className="grid min-h-dvh place-items-center p-6">
      <div className="max-w-md space-y-4 text-center">
        <Wordmark />
        <h1 className="text-3xl font-extrabold tracking-tight">The kitchen is being set up.</h1>
        <p className="text-muted">Genie will take your order here shortly.</p>
      </div>
    </main>
  );
}
