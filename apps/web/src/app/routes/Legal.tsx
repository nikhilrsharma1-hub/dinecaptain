import { useEffect } from "react";
import { Link } from "react-router";
import { Logo } from "@/ui";

const UPDATED = "4 December 2026";

function Shell({ title, children }: { title: string; children: React.ReactNode }) {
  useEffect(() => { document.title = `${title} · DineCaptain`; }, [title]);
  return (
    <div className="min-h-dvh bg-surface-3 px-4 py-8">
      <main className="prose-dc mx-auto max-w-[760px] rounded-xl bg-surface p-6 shadow-card md:p-10">
        <Link to="/" aria-label="DineCaptain home"><Logo size={24} /></Link>
        <h1 className="mt-6 font-display text-3xl font-bold">{title}</h1>
        <p className="mt-1 text-sm text-ink-2">Last updated {UPDATED}. Draft for review by a qualified lawyer before wide release.</p>
        <div className="mt-6 grid gap-4 text-[15px] leading-7 [&_h2]:mt-4 [&_h2]:text-lg [&_h2]:font-bold [&_li]:ml-5 [&_li]:list-disc">{children}</div>
      </main>
    </div>
  );
}

/** Terms for restaurants using DineCaptain. */
export function TermsPage() {
  return (
    <Shell title="Terms of service">
      <p>These terms cover your use of DineCaptain, a cloud service for running a restaurant: table ordering, staff and kitchen apps, billing, customer rewards and optional camera assistance. By creating an account you agree to them on behalf of your business.</p>
      <h2>Your account</h2>
      <ul><li>Keep your sign-in details private and tell us about any misuse.</li><li>You are responsible for what your staff do with the accounts you give them, and for removing people who leave.</li><li>You must be allowed to act for the restaurant you register.</li></ul>
      <h2>Your data</h2>
      <ul><li>Your menus, orders, bills, customers and other records belong to you. You can export them at any time from Settings.</li><li>We process them only to run the service for you, keep it secure and support you.</li><li>Each restaurant's data is kept separate from every other restaurant's.</li></ul>
      <h2>Guests, customers and cameras</h2>
      <ul><li>You are responsible for telling your guests and staff how you use DineCaptain, including any cameras, and for getting the consent the law requires (for example for marketing messages).</li><li>Camera readings are estimates to help staff. They never decide payments, identity or discipline.</li></ul>
      <h2>Payments and taxes</h2>
      <p>Bills are calculated from your menu and tax settings. You are responsible for your tax registration, invoice requirements and the amounts you charge. Check your settings with your accountant.</p>
      <h2>Acceptable use</h2>
      <p>Don't use DineCaptain to break the law, to send unwanted messages, to try to access other restaurants' data, or to overload or attack the service.</p>
      <h2>Availability</h2>
      <p>DineCaptain needs an internet connection. We work to keep it running and back up data, but we cannot promise it will never be interrupted. Keep a manual fallback (paper KOTs, cash) for outages.</p>
      <h2>Closing your account</h2>
      <p>You can close your restaurant from Settings. Staff lose access at once. Export your data first: after the retention period it is deleted.</p>
      <h2>Changes and contact</h2>
      <p>We will tell you about important changes to these terms before they apply. Questions: write to us through your DineCaptain account.</p>
    </Shell>
  );
}

/** How DineCaptain handles personal data. */
export function PrivacyPage() {
  return (
    <Shell title="Privacy policy">
      <p>This policy explains what personal data DineCaptain handles, for whom and why. Restaurants decide how they use DineCaptain; for their guests' and staff's data, the restaurant is responsible and DineCaptain processes it on the restaurant's behalf.</p>
      <h2>What we handle</h2>
      <ul>
        <li><b>Restaurant accounts:</b> names, work emails, roles and sign-in records.</li>
        <li><b>Guests:</b> orders and requests from a table (no account needed). If a guest joins a restaurant's rewards: name, mobile number, optional birthday, visits and rewards, and whether they agreed to WhatsApp messages.</li>
        <li><b>Bookings:</b> the name, phone number and party size a guest gives when booking.</li>
        <li><b>Cameras (if a restaurant switches them on):</b> pictures are analysed to estimate seated guests and raised hands. Faces are not recognised and guests are never identified. Only the latest still picture per camera is kept for setting up table areas.</li>
      </ul>
      <h2>Why</h2>
      <p>To run the restaurant's service (orders, kitchen, bills, bookings), to give rewards a guest signed up for, to keep the service secure, and to support restaurants. We do not sell personal data or use it for our own advertising.</p>
      <h2>Messages</h2>
      <p>Marketing messages are sent only to people who agreed, and stop as soon as they reply STOP or tell the restaurant.</p>
      <h2>Where and how long</h2>
      <p>Data is stored on servers in India, encrypted in transit, with each restaurant's data kept separate. It is kept while the restaurant uses DineCaptain and deleted after the restaurant closes its account and the retention period ends.</p>
      <h2>Your choices</h2>
      <p>Guests can ask the restaurant to see, correct or delete their details, or use "Privacy" on the restaurant's rewards page. Restaurants can export or delete their data from Settings.</p>
      <h2>Contact</h2>
      <p>Questions about a restaurant's use of your data: ask the restaurant. Questions about DineCaptain: write to us through a DineCaptain account.</p>
    </Shell>
  );
}
