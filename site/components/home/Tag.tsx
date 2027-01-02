import { CAPABILITIES, WHERE, type Capability } from "@/lib/capabilities";

/** Says plainly whether a part comes with the download. */
export function Tag({ of }: { of: Capability }) {
  const { where } = CAPABILITIES[of];
  return (
    <span className="tag" data-where={where}>
      <i aria-hidden="true" />
      {WHERE[where].tag}
    </span>
  );
}
