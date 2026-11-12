#!/usr/bin/env node
// A Claude Code PreToolUse hook (matcher: Bash) that refuses a `git commit` which would skip the
// repo's commit-msg hook. That hook keeps AI authorship and attribution out of commits, and a git
// hook cannot stop `--no-verify`, because git skips it. This runs before the command does.
//
// It looks at the command's words, never at the text inside a quoted message or a heredoc, so a
// commit message that mentions --no-verify is fine. Refused:
//   git commit --no-verify | -n | -anm ... | --no-ver (git accepts a unique prefix)
//   git -c core.hooksPath=... commit   (turns every hook off, the same as --no-verify)
// Seen through: && ; | $( ) chains, `sudo`/`env`/`VAR=1` prefixes, `git -C dir`, `bash -c '...'`.
//
// Not a security boundary: it stops the direct bypass an agent would type, not a determined one
// (a script that runs git, `git config core.hooksPath`, deleting .git/hooks/commit-msg).
//
// Protocol: the tool call arrives as JSON on stdin; exit 2 with a message on stderr refuses it and
// the message goes back to the model. Any other outcome lets the command run, so a hook that cannot
// read its input never blocks a session. The backend repo has an identical copy; change both.
import { basename } from 'node:path';
import { pathToFileURL } from 'node:url';

const NO_VERIFY =
	'`git commit --no-verify` (or -n) skips the commit-msg hook that keeps AI authorship and ' +
	'attribution out of this repo. Do not skip it: fix what the hook reported and commit again. ' +
	'If the hook itself is failing wrongly, stop and tell the user.';
const HOOKS_PATH =
	'Overriding core.hooksPath on `git commit` turns off the repo commit hooks, the same as ' +
	'--no-verify. Commit without the override. If the hook itself is failing wrongly, stop and ' +
	'tell the user.';

/** Wrappers that run the rest of the line as a command. */
const WRAPPERS = new Set(['sudo', 'env', 'command', 'exec', 'nohup', 'time', 'nice', 'xargs']);
const SHELLS = new Set(['bash', 'sh', 'zsh', 'dash']);
/** Short options of `git commit` whose value is the next word, or the rest of the same word. */
const SHORT_WITH_VALUE = new Set(['m', 'F', 'C', 'c', 't']);
/** Long options of `git commit` whose value may be the next word. */
const LONG_WITH_VALUE = new Set([
	'message',
	'file',
	'author',
	'date',
	'reuse-message',
	'reedit-message',
	'fixup',
	'squash',
	'template',
	'cleanup',
	'pathspec-from-file',
	'trailer'
]);
/** `git` options before the subcommand whose value is the next word. */
const GIT_OPTION_WITH_VALUE = new Set(['-C', '--git-dir', '--work-tree', '--namespace']);

/**
 * Drops heredoc bodies. A commit message written with `<<'EOF'` is data, and it often says
 * "--no-verify" in prose, so it must not be read as the command.
 * @param {string} command
 */
function stripHeredocs(command) {
	const out = [];
	let end = null;
	for (const line of command.split('\n')) {
		if (end !== null) {
			if (line.trim() === end) end = null;
			continue;
		}
		out.push(line);
		const start = /(?<!<)<<-?\s*(?:'([^']+)'|"([^"]+)"|\\?([A-Za-z_]\w*))/.exec(line);
		if (start) end = start[1] ?? start[2] ?? start[3];
	}
	return out.join('\n');
}

/**
 * Splits a command line into simple commands, each a list of words. Quotes and escapes are
 * resolved, so a quoted message is one word. Operators and parentheses end a command, so the
 * inside of `$(...)` is seen as a command of its own.
 * @param {string} command
 * @returns {string[][]}
 */
function splitSegments(command) {
	/** @type {string[][]} */
	const segments = [[]];
	/** @type {string | null} */
	let word = null;
	const endWord = () => {
		if (word !== null) segments[segments.length - 1].push(word);
		word = null;
	};
	const endCommand = () => {
		endWord();
		if (segments[segments.length - 1].length) segments.push([]);
	};
	for (let i = 0; i < command.length; i++) {
		const c = command[i];
		if (c === "'") {
			word ??= '';
			const close = command.indexOf("'", i + 1);
			word += command.slice(i + 1, close === -1 ? command.length : close);
			i = close === -1 ? command.length : close;
		} else if (c === '"') {
			word ??= '';
			for (i++; i < command.length && command[i] !== '"'; i++) {
				if (command[i] === '\\' && '"\\$`'.includes(command[i + 1] ?? '')) i++;
				word += command[i];
			}
		} else if (c === '\\') {
			word ??= '';
			if (command[i + 1] === '\n') i++;
			else if (i + 1 < command.length) word += command[++i];
		} else if (c === '#' && word === null) {
			while (i + 1 < command.length && command[i + 1] !== '\n') i++;
		} else if (c === ' ' || c === '\t') {
			endWord();
		} else if (';|&()`\n'.includes(c)) {
			endCommand();
		} else {
			word ??= '';
			word += c;
		}
	}
	endWord();
	return segments.filter((words) => words.length);
}

/** @param {string} option a long option, such as `--no-ver` */
const isNoVerify = (option) => option.length >= 6 && '--no-verify'.startsWith(option);

/**
 * @param {string[]} words
 * @param {number} depth
 * @returns {string | null}
 */
function checkSegment(words, depth) {
	let i = 0;
	let wrapped = false;
	while (i < words.length) {
		const word = words[i];
		const isWrapper = WRAPPERS.has(basename(word));
		if (!isWrapper && !/^[A-Za-z_]\w*=/.test(word) && !(wrapped && word.startsWith('-'))) break;
		wrapped ||= isWrapper;
		i++;
	}
	const head = basename(words[i] ?? '');

	if (SHELLS.has(head)) {
		const flag = words.findIndex((w, k) => k > i && /^-[a-z]*c[a-z]*$/.test(w));
		return flag === -1 || flag + 1 >= words.length
			? null
			: findViolation(words[flag + 1], depth + 1);
	}
	if (head === 'eval') return findViolation(words.slice(i + 1).join(' '), depth + 1);
	if (head !== 'git') return null;

	let j = i + 1;
	const configs = [];
	while (j < words.length && words[j].startsWith('-')) {
		if (words[j] === '-c') configs.push(words[j + 1] ?? '');
		j += words[j] === '-c' || GIT_OPTION_WITH_VALUE.has(words[j]) ? 2 : 1;
	}
	if (words[j] !== 'commit') return null;
	if (configs.some((config) => /^core\.hookspath=/i.test(config))) return HOOKS_PATH;

	for (let k = j + 1; k < words.length; k++) {
		const word = words[k];
		if (word === '--') break;
		if (word.startsWith('--')) {
			const option = word.split('=')[0];
			if (isNoVerify(option)) return NO_VERIFY;
			if (LONG_WITH_VALUE.has(option.slice(2)) && !word.includes('=')) k++;
		} else if (word.startsWith('-') && word.length > 1) {
			for (let p = 1; p < word.length; p++) {
				const letter = word[p];
				if (letter === 'n') return NO_VERIFY;
				if (SHORT_WITH_VALUE.has(letter)) {
					if (p === word.length - 1) k++;
					break;
				}
				if (letter === 'S' || letter === 'u') break;
			}
		}
	}
	return null;
}

/**
 * Why a shell command may not run, or null when it may.
 * @param {string} command
 * @param {number} [depth] how many `bash -c` / `eval` layers deep this is
 * @returns {string | null}
 */
export function findViolation(command, depth = 0) {
	if (depth > 3) return null;
	for (const words of splitSegments(stripHeredocs(command))) {
		const reason = checkSegment(words, depth);
		if (reason) return reason;
	}
	return null;
}

async function main() {
	const chunks = [];
	for await (const chunk of process.stdin) chunks.push(chunk);
	let input;
	try {
		input = JSON.parse(Buffer.concat(chunks).toString('utf8'));
	} catch {
		return;
	}
	if (input?.tool_name !== 'Bash' || typeof input.tool_input?.command !== 'string') return;
	const reason = findViolation(input.tool_input.command);
	if (reason) {
		process.stderr.write(`Blocked: ${reason}\n`);
		process.exitCode = 2;
	}
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) await main();
