const FAQ_ITEMS = [
  {
    question: 'What is Edward?',
    answer: 'Edward is an open-source personal assistant that runs on your own Mac, for one person. He remembers what you tell him and where he heard everything else, answers in his app and in iMessage, comes back when he said he would, and works on a computer of his own. He also decides how he looks, learns from how things went and can change his own app.',
  },
  {
    question: 'Is my data private?',
    answer: 'Edward keeps his memories, conversations, documents and files in your own PostgreSQL database on your Mac. Every model call goes to the Claude API, which sees what that call sends: the conversation, the memories retrieved for it and the tool results. Voice (ElevenLabs), Gmail (Google), Twilio and Brave Search are only used if you set them up.',
  },
  {
    question: 'What AI models does Edward use?',
    answer: 'The Claude API, with a model per purpose: Sonnet 5.5 for conversations, his wakes and his screens, Haiku 5.5 for memory work and noticing, and Opus 5.5 for evaluations. You bring your own Anthropic API key, and each purpose can be changed in .env.',
  },
  {
    question: 'What does it cost?',
    answer: 'Edward is free and open source under Apache 2.0. You pay Anthropic for what he uses, and he stops himself at a daily spend cap you set ($5 by default): background work stops first, then his own turns, while your own turns can run into a small reserve. The app shows each day’s spend.',
  },
  {
    question: 'What do I need to run it?',
    answer: 'A Mac with Apple silicon that can stay on (a Mac mini makes a good host), Homebrew, the Xcode command-line tools and an Anthropic API key. Intel Macs, Linux and Windows are not supported: Edward depends on macOS for his sandbox, Messages, Mail, Calendar and launchd.',
  },
  {
    question: 'Can Edward send messages on my behalf?',
    answer: 'Yes, once you let him read Messages: he sends from your own iMessage account, signed as Edward. He writes only to people you asked him to, the chat he was asked in, or someone who addressed him in the last day. Friends can ask him with @Edward, inside limits, and unknown numbers wait for you.',
  },
  {
    question: 'Will he do things without asking?',
    answer: 'Yes, and you can always see what and why. He wakes up by himself, works on goals that run over days, and writes a journal entry whenever he acts on his own. In the free version his guard rails are on, so he only writes to people you asked him to or who wrote to him. Reading your messages and speaking up about them is off until you turn it on.',
  },
  {
    question: 'Can he really change himself?',
    answer: 'Yes, in two ways. He can change his own app while it runs, and every change can be undone. He can also build changes to his own code, with Claude Code signed in on his Mac: he works in a separate copy, the tests have to pass, a second model reviews the sensitive ones, and then he puts it live. If the new version breaks, he goes back to the one before.',
  },
  {
    question: 'Is the free version the same Edward as in the film?',
    answer: 'Most of it. The original Edward runs for the person who made him, with fewer limits and a few parts tied to one home, such as buying things with a prepaid card. The free version starts with guard rails on and a daily spend cap of $5, and the list above says what comes with it and what does not.',
  },
  {
    question: 'Is his shell safe?',
    answer: 'It runs under a macOS Seatbelt sandbox that keeps him from his own keys, his running code, his databases and your other apps. It is not a containment boundary: the shell runs as your macOS user. For strong isolation, run Edward as a separate macOS user; the docs walk through it.',
  },
  {
    question: 'I run the March 2026 release. Can I upgrade?',
    answer: 'Yes, from March or from October. Your memories, conversations, documents, files and scheduled events are kept and moved over on the first start. Back up first, then follow the upgrade guide in the docs.',
  },
];

export default function FAQSection() {
  const jsonLd = {
    '@context': 'https://schema.org',
    '@type': 'FAQPage',
    mainEntity: FAQ_ITEMS.map((item) => ({
      '@type': 'Question',
      name: item.question,
      acceptedAnswer: { '@type': 'Answer', text: item.answer },
    })),
  };

  return (
    <section className="faq" id="questions">
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd) }} />
      <h2>Fair questions.</h2>
      <div>
        {FAQ_ITEMS.map((item) => (
          <details key={item.question}>
            <summary>{item.question}</summary>
            <p>{item.answer}</p>
          </details>
        ))}
      </div>
    </section>
  );
}
