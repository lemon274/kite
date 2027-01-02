// Kite's models in pi, without typing any of them in. It asks Kite which models
// there are when pi starts and whenever pi looks again, so both always agree.
//
//   pi install git:github.com/lemon274/kite
//
// or put only this file into ~/.pi/agent/extensions.
//
// With Kite on another PC, tell pi where: KITE_URL=http://192.168.1.20:8085/v1
// and the key, if that Kite asks for one: KITE_KEY=...

import { execFile } from "node:child_process";
import { homedir } from "node:os";
import { join } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const elsewhere = process.env.KITE_URL?.replace(/\/+$/, "");
const key = process.env.KITE_KEY || "kite"; // most need none, and pi insists on something
const HERE = "http://127.0.0.1:8085/v1";

let closed = false; // its models are known, but nothing answers for them now

/** What `kite status --json` says, or nothing when Kite isn't here or isn't running. */
function ask(signal?: AbortSignal): Promise<any> {
	const words = ["status", "--json"];
	const local = process.env.LOCALAPPDATA ?? join(homedir(), "AppData", "Local");
	const ways: [string, string[]][] =
		process.platform === "win32"
			? [[join(local, "Programs", "Kite", "python", "python.exe"), ["-B", "-X", "utf8", "-m", "kite_windows", ...words]]]
			: [[join(homedir(), ".local", "bin", "kite"), words], ["kite", words]];
	const attempt = ([program, line]: [string, string[]]) =>
		new Promise<any>((done) => {
			execFile(program, line, { signal, timeout: 5000, windowsHide: true, maxBuffer: 1 << 26 }, (error, said) => {
				try {
					done(error ? undefined : JSON.parse(said));
				} catch {
					done(undefined);
				}
			});
		});
	return ways.reduce(async (before, way) => (await before) ?? attempt(way), Promise.resolve(undefined as any));
}

const number = (label: string) => Number.parseInt(label) * (/k$/i.test(label) ? 1024 : 1);

/** Which of pi's levels do something for this model. Kite takes care of what it understands. */
function levels(labels: string[]) {
	const off = labels.includes("Off") ? "none" : null;
	if (labels.length <= 2) return { off, minimal: null, low: null, medium: "medium", high: null };
	return { off, minimal: null, low: "low", medium: "medium", high: "high", ...(labels.includes("Highest") ? { xhigh: "xhigh" } : {}), ...(labels.includes("Longest") ? { max: "max" } : {}) };
}

function entry(id: string, name: string, context = 32768, thinking?: string[], pictures = false) {
	return {
		id,
		name,
		reasoning: !!thinking,
		...(thinking ? { thinkingLevelMap: levels(thinking) } : {}),
		input: (pictures ? ["text", "image"] : ["text"]) as ("text" | "image")[],
		cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
		contextWindow: context,
		maxTokens: Math.min(16384, context >> 1),
		compat: { supportsDeveloperRole: false, supportsReasoningEffort: true, supportsStore: false, maxTokensField: "max_tokens" as const, thinkingFormat: "openai" as const },
	};
}

async function find(signal?: AbortSignal) {
	if (elsewhere) {
		const answer = await fetch(`${elsewhere}/models`, { signal: signal ?? AbortSignal.timeout(5000), headers: { Authorization: `Bearer ${key}` } });
		if (answer.status === 401) throw new Error(`The Kite at ${elsewhere} asks for its key. Set KITE_KEY to the one in its settings.`);
		if (!answer.ok) return undefined;
		// A Kite before 1.7 tells only the names.
		const { data } = (await answer.json()) as { data: { id: string; name?: string; context_length?: number; thinking?: string[]; architecture?: { input_modalities?: string[]; output_modalities?: string[] } }[] };
		return data
			.filter(({ id, architecture }) => !id.includes("@") && (architecture?.output_modalities ?? ["text"]).includes("text")) // not those that make pictures or music
			.map((one) => entry(one.id, one.name || one.id, one.context_length, one.thinking?.length ? one.thinking : undefined, one.architecture?.input_modalities?.includes("image")));
	}
	const state = await ask(signal);
	closed = state?.stays === false;
	if (!state) return undefined;
	return state.models
		.filter((model: any) => !model.error && !model.makes)
		.map((model: any) => {
			const setting = (key: string) => model.settings.find((one: any) => one.key === key);
			const context = number(setting("context")?.value ?? "");
			const pictures = model.pictures && setting("pictures")?.value !== "Off";
			return { ...entry(model.name, model.title, context || undefined, setting("thinking")?.choices.map((one: any) => one.label), pictures), baseUrl: state.address };
		});
}

export default async function (pi: ExtensionAPI) {
	let wrong = "";
	const look = (signal?: AbortSignal) =>
		find(signal).then(
			(found) => ((wrong = ""), found),
			(error) => ((wrong = String(error?.message ?? "").startsWith("The Kite") ? error.message : ""), undefined),
		);
	let models = await look();
	pi.registerProvider("kite", {
		name: "Kite",
		baseUrl: elsewhere ?? HERE,
		apiKey: elsewhere ? key : "kite",
		api: "openai-completions",
		models: models ?? [],
		async refreshModels({ signal }) {
			models = (await look(signal)) ?? models;
			return models ?? [];
		},
	});
	pi.on("session_start", (_, ctx) => {
		if (closed && ctx.hasUI) return ctx.ui.notify("Kite isn't open. Open it to use its models.", "warning");
		if (models?.length || !ctx.hasUI) return;
		ctx.ui.notify(wrong ? wrong : models ? "Kite has no models yet. Open Kite and get one." : `Kite doesn't answer${elsewhere ? ` at ${elsewhere}` : ""}. Is it running?`, "warning");
	});
}
