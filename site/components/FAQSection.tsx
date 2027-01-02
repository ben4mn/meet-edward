const FAQ_ITEMS = [
  {
    question: 'What is Edward?',
    answer: 'An experiment in what happens when you give an AI tools instead of rules. In practice he’s an open-source assistant that runs on your own Mac, for one person. You talk to him in his app or in iMessage. He remembers what you tell him, and if he says he’ll check on something later, he does. He has eighteen tools and almost nothing in the code says when to use them, so you won’t always guess what he’ll do next.',
  },
  {
    question: 'Is my data private?',
    answer: 'Edward keeps his memories, conversations, documents and files in your own PostgreSQL database on your Mac. Every model call goes to the Claude API, which sees what that call sends: the conversation, the memories retrieved for it and the tool results. Voice (ElevenLabs), Gmail (Google), Twilio and Brave Search are only used if you set them up.',
  },
  {
    question: 'What AI models does Edward use?',
    answer: 'The Claude API, with a model per purpose: Sonnet 5.6 for conversations and his own thinking, Haiku 5.5 for memory work, noticing and his screens, and Opus 5.6 for reviewing his changes to himself. You bring your own Anthropic API key, and each purpose can be changed in .env.',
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
    answer: 'Yes, and you can always see what and why. He wakes up by himself, works on goals that run over days, and writes a journal entry whenever he acts on his own. Guard rails are on by default, so he only writes to people you asked him to or who wrote to him. Reading your messages and speaking up about them is off until you turn it on.',
  },
  {
    question: 'Can he really change himself?',
    answer: 'Yes, in two ways. He can change his own app while it runs, and every change can be undone. He can also build changes to his own code, with Claude Code signed in on his Mac: he works in a separate copy, the tests have to pass, a second model reviews the sensitive ones, and then he puts it live. If the new version breaks, he goes back to the one before.',
  },
  {
    question: 'Is the free version the same Edward as in the film?',
    answer: 'Yes, apart from a few pieces made for one home, such as an iPhone app. He remembers, picks his own shape, edits his own rules and builds changes to himself. The list above says what works right away and what you switch on.',
  },
  {
    question: 'Is his shell safe?',
    answer: 'It runs under a macOS Seatbelt sandbox that keeps him from his own keys, his running code, his databases and your other apps. It is not a containment boundary: the shell runs as your macOS user. For strong isolation, run Edward as a separate macOS user; the docs walk through it.',
  },
  {
    question: 'I already run an older Edward. Can I upgrade?',
    answer: 'Yes. Your memories, conversations, documents, files and scheduled events are kept, and move over on the first start. From October 2026 it takes about twenty minutes. From March, go by way of October. Back up first, then follow the upgrade guide in the docs.',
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
