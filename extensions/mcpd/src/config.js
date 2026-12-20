import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

export const HOME = process.env.MCPD_HOME || join(homedir(), ".mcpd");
export const CONFIG_PATH = join(HOME, "config.json");
export const DEFAULT_PORT = 11431;

export function loadConfig() {
  try {
    const cfg = JSON.parse(readFileSync(CONFIG_PATH, "utf8"));
    cfg.servers ||= {};
    cfg.port ||= DEFAULT_PORT;
    return cfg;
  } catch {
    return { port: DEFAULT_PORT, servers: {} };
  }
}

export function saveConfig(cfg) {
  mkdirSync(HOME, { recursive: true });
  writeFileSync(CONFIG_PATH, JSON.stringify(cfg, null, 2) + "\n");
}
