import { LogoLockup } from "../components/Logo";
import Footer from "../components/Footer";

const UPDATED = "December 2026";

export default function TermsPage() {
  return (
    <div className="main-column">
      <header className="topbar">
        <a href="/" className="icon-btn" aria-label="Back to chat">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            <path d="M19 12H5M11 18l-6-6 6-6" />
          </svg>
        </a>
        <span className="topbar-title">
          <LogoLockup size={22} />
        </span>
        <span className="spacer" />
        <a className="topbar-sub" href="/">
          Open chat
        </a>
      </header>

      <div className="page-scroll">
        <article className="prose">
          <h1>Terms of Service</h1>
          <p>
            <small>Effective {UPDATED} · Vebox, Tashkent, Uzbekistan</small>
          </p>

          <p>
            Welcome to VeboxAI, a voice-first assistant operated by Vebox ("Vebox", "we", "us").
            These Terms of Service ("Terms") govern your access to and use of the VeboxAI
            application available at <strong>ai.vebox.uz</strong> and related websites operated
            by Vebox ("the Service"). By creating an account or using the Service you agree to
            these Terms. If you do not agree, please do not use the Service.
          </p>

          <h2>1. The Service</h2>
          <p>
            VeboxAI lets you converse with an AI assistant by voice or text. The Service may
            include speech recognition, spoken responses, conversation history, and related
            features. We may add, change, or retire features over time to improve the product.
          </p>

          <h2>2. Accounts</h2>
          <ul>
            <li>You may sign up with an email address and password or by using GitHub sign-in.</li>
            <li>You must provide accurate information and keep your credentials confidential.</li>
            <li>You are responsible for all activity that happens under your account.</li>
            <li>You must be at least 13 years old (or the minimum age in your country) to use the Service.</li>
          </ul>

          <h2>3. Acceptable use</h2>
          <p>You agree not to misuse the Service. In particular, you will not:</p>
          <ul>
            <li>Use the Service to violate any applicable law or regulation;</li>
            <li>Attempt to gain unauthorized access to other accounts, systems, or networks;</li>
            <li>Probe, scan, or test the vulnerability of the Service or bypass its rate limits;</li>
            <li>Reverse engineer, scrape at scale, or resell the Service without our written consent;</li>
            <li>Upload content that infringes the rights of others or is harmful, abusive, or fraudulent.</li>
          </ul>

          <h2>4. Your content</h2>
          <p>
            You retain ownership of the messages, voice recordings, and other content you
            submit. To operate the Service we process this content to generate responses,
            maintain your conversation history, and keep the Service secure. You grant Vebox a
            limited, non-exclusive license to host and process your content solely for
            providing and improving the Service. Conversation history is private to your
            account and is not sold to third parties.
          </p>

          <h2>5. AI output</h2>
          <p>
            VeboxAI generates responses automatically. Output may be inaccurate, incomplete,
            or outdated. <strong>Do not rely on AI output as professional advice</strong>
            (medical, legal, financial, safety-critical, or similar). Verify important
            information independently.
          </p>

          <h2>6. Voice and likeness</h2>
          <p>
            The Service speaks responses using licensed neural voices. Do not use the Service
            to impersonate real persons, to fabricate endorsements, or to produce deceptive
            audio.
          </p>

          <h2>7. Rate limits and fair use</h2>
          <p>
            To keep the Service reliable for everyone, we apply fair-use limits on message
            volume, recording length, and API traffic. Limits are applied kindly — you will
            usually receive a friendly notice rather than an abrupt block — but repeated or
            extreme abuse may result in temporary or permanent restriction of your account.
          </p>

          <h2>8. Our intellectual property</h2>
          <p>
            The Service, including its software, design, logos, and branding, is owned by
            Vebox and protected by intellectual property laws. "VeboxAI" and the Vebox logo
            are marks of Vebox. These Terms do not grant you any right to use our branding
            except as needed to use the Service normally.
          </p>

          <h2>9. Termination</h2>
          <p>
            You may stop using the Service at any time and request deletion of your account by
            contacting us. We may suspend or terminate accounts that violate these Terms, risk
            the security of the Service, or create legal exposure. Where reasonable, we will
            give you notice and an opportunity to export your data.
          </p>

          <h2>10. Disclaimers</h2>
          <p>
            The Service is provided "as is" and "as available" without warranties of any kind,
            express or implied, including merchantability, fitness for a particular purpose,
            and non-infringement. We do not warrant that the Service will be uninterrupted,
            error-free, or secure.
          </p>

          <h2>11. Limitation of liability</h2>
          <p>
            To the maximum extent permitted by law, Vebox and its team will not be liable for
            any indirect, incidental, special, consequential, or punitive damages, or any loss
            of data, profits, or goodwill, arising from your use of the Service. Our total
            liability for any claim relating to the Service is limited to the amount you paid
            Vebox in the twelve months before the claim, or USD 50 if you have paid nothing.
          </p>

          <h2>12. Changes to these Terms</h2>
          <p>
            We may update these Terms from time to time. For material changes we will provide
            notice through the Service or by email. Continuing to use the Service after changes
            take effect constitutes acceptance of the updated Terms.
          </p>

          <h2>13. Contact</h2>
          <p>
            Questions about these Terms? Reach us at{" "}
            <a href="https://vebox.uz">vebox.uz</a> — we read every message.
          </p>

          <p style={{ marginTop: 36 }}>
            <a href="/">← Back to VeboxAI</a>
          </p>
        </article>
        <Footer />
      </div>
    </div>
  );
}
