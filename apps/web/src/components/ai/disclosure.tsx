import type { AiStatus } from "@/lib/api/queries";
import { formatNumber } from "@/lib/format";

/** What is sent, to whom, and how it is kept: shown before anything is enabled or sent. */
export function DisclosureDetails({
  status,
  showBudget = true,
}: {
  status: AiStatus;
  showBudget?: boolean;
}) {
  const { disclosure } = status;
  const sections: [string, string[]][] = [
    ["What is sent", disclosure.sent],
    ["What is not sent", disclosure.not_sent],
    ["How it is kept", disclosure.retention],
  ];
  return (
    <div className="flex flex-col gap-4 text-sm leading-6">
      <p>
        <span className="font-medium">Provider:</span> {disclosure.provider}
        {status.model ? ` (model ${status.model})` : ""}
      </p>
      {sections.map(([title, items]) => (
        <div key={title}>
          <h3 className="font-medium">{title}</h3>
          <ul className="mt-1 ml-5 list-disc">
            {items.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      ))}
      {disclosure.links.length > 0 && (
        <ul className="flex flex-col gap-1">
          {disclosure.links.map((link) => (
            <li key={link.url}>
              <a
                href={link.url}
                target="_blank"
                rel="noreferrer noopener"
                className="text-indigo-700 underline underline-offset-2 dark:text-indigo-300"
              >
                {link.title}
              </a>
            </li>
          ))}
        </ul>
      )}
      <p className="text-slate-600 dark:text-slate-400">
        {showBudget && (
          <>
            Budget: {formatNumber(status.tokens_used)} of{" "}
            {formatNumber(status.monthly_token_budget)} tokens used this month.{" "}
          </>
        )}
        Disclosure version {disclosure.version}.
      </p>
    </div>
  );
}

const REASONS: Record<string, string> = {
  ai_not_configured: "AI explanations aren't set up on this server.",
  ai_key_missing: "AI explanations are selected on this server, but its API key isn't set.",
  ai_disabled: "AI explanations are off in this workspace.",
  disclosure_outdated: "What AI explanations send has changed since an owner last reviewed it.",
};

export function unavailableText(status: AiStatus): string {
  return REASONS[status.unavailable_reason ?? ""] ?? "AI explanations aren't available.";
}
