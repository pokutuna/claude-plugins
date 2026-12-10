// Loads things.js into Node without Things or osascript.
// The script is evaluated in a function scope whose JXA globals
// (Application, ObjC, $) are stand-ins, so nothing reaches the real app.

import { readFileSync } from "node:fs";

const SCRIPT = new URL(
  "../../skills/things-app/scripts/things.js",
  import.meta.url,
);
const SOURCE = readFileSync(SCRIPT, "utf8").replace(/^#!.*\n/, "");

class Exit extends Error {
  constructor(code) {
    super("exit " + code);
    this.code = code;
  }
}

// fake: a fake Things from fake-things.mjs, or undefined for "Things must not
// be contacted" (any contact throws and is recorded).
export function loadThings(fake) {
  let contacts = 0;
  function Application() {
    contacts++;
    if (!fake) throw new Error("Things must not be contacted");
    return fake.app;
  }
  Application.currentApplication = function () {
    contacts++;
    if (!fake) throw new Error("the shell must not be used");
    return { includeStandardAdditions: false, doShellScript: fake.shell };
  };

  let stderr = "";
  const $ = {
    NSUTF8StringEncoding: 4,
    NSString: {
      alloc: {
        initWithUTF8String: (s) => ({ dataUsingEncoding: () => s }),
      },
    },
    NSFileHandle: {
      fileHandleWithStandardError: {
        writeData: (data) => {
          stderr += data;
        },
      },
    },
    exit: (code) => {
      throw new Exit(code);
    },
  };
  const ObjC = { import() {} };

  const api = new Function(
    "Application",
    "ObjC",
    "$",
    SOURCE + "\nreturn { run, parseArgs };",
  )(Application, ObjC, $);

  return {
    parseArgs: api.parseArgs,
    contacted: () => contacts > 0,
    // Runs the CLI as osascript would: the return value is stdout.
    run(...argv) {
      stderr = "";
      let stdout = "";
      let exitCode = 0;
      try {
        const out = api.run(argv);
        stdout = out === undefined ? "" : String(out);
      } catch (e) {
        if (!(e instanceof Exit)) throw e;
        exitCode = e.code;
      }
      return { stdout, stderr, exitCode };
    },
  };
}
