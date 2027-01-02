import Link from "next/link";

/* eslint-disable @next/next/no-img-element */
const him = <img src="/edward/as-introduction.webp" alt="" width={504} height={480} loading="lazy" />;

export function Everywhere() {
  return (
    <section className="everywhere" id="everywhere">
      <h2>One Edward. Everywhere you are.</h2>
      <p className="lead">
        He can be in a chat, a text and an errand at the same time. It’s all
        him, so he never asks you the same thing twice.
      </p>
      <div className="devices" role="img" aria-label="The same Edward on a phone, a laptop and a kitchen screen">
        <div className="phone"><b>5:42</b>{him}</div>
        <div className="laptop">
          <div>
            <b>Good evening, Ellis.</b>
            <p className="card">Biscuit’s walk at 6<span>Dry until eight. Go now.</span></p>
            {him}
          </div>
        </div>
        <div className="kitchen"><b>5:42</b><span>Kitchen</span>{him}</div>
      </div>
      <Link className="button" href="/a-day">See a whole day with him</Link>
    </section>
  );
}
