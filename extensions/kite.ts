// Kite's models in pi, without typing any of them in. It asks Kite which models
// there are when pi starts and whenever pi looks again, so both always agree.
//
//   pi install git:github.com/lemon274/kite
//
// or put only this file into ~/.pi/agent/extensions.
//
// With Kite on another PC, tell pi where: KITE_URL=http://192.168.1.20:8085/v1

import { execFile } from "node:child_process";
import { homedir } from "node:os";
import { join } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const elsewhere = process.env.KITE_URL?.replace(/\/+$/, "");
const HERE = "http://127.0.0.1:8085/v1";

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
		// Only the names are told over the network.
		const answer = await fetch(`${elsewhere}/models`, { signal: signal ?? AbortSignal.timeout(5000) });
		const { data } = (await answer.json()) as { data: { id: string }[] };
		return data.filter(({ id }) => !id.includes("@")).map(({ id }) => entry(id, id));
	}
	const state = await ask(signal);
	if (!state) return undefined;
	return state.models
		.filter((model: any) => !model.error)
		.map((model: any) => {
			const setting = (key: string) => model.settings.find((one: any) => one.key === key);
			const context = number(setting("context")?.value ?? "");
			const pictures = model.pictures && setting("pictures")?.value !== "Off";
			return { ...entry(model.name, model.title, context || undefined, setting("thinking")?.choices.map((one: any) => one.label), pictures), baseUrl: state.address };
		});
}

export default async function (pi: ExtensionAPI) {
	let models = await find().catch(() => undefined);
	pi.registerProvider("kite", {
		name: "Kite",
		baseUrl: elsewhere ?? HERE,
		apiKey: "kite", // Kite needs none, and pi insists
		api: "openai-completions",
		models: models ?? [],
		async refreshModels({ signal }) {
			models = (await find(signal).catch(() => undefined)) ?? models;
			return models ?? [];
		},
	});
	pi.on("session_start", (_, ctx) => {
		if (models?.length || !ctx.hasUI) return;
		ctx.ui.notify(models ? "Kite has no models yet. Open Kite and get one." : `Kite doesn't answer${elsewhere ? ` at ${elsewhere}` : ""}. Is it running?`, "warning");
	});
}
