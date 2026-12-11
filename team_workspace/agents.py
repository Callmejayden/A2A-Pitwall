"""Local administrator registrations and employee-editable agent settings."""
import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from pydantic import BaseModel, Field, ConfigDict, ValidationError


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]*$")
    skills: list[str] = Field(default_factory=list, max_length=32)
    tools: list[str] = Field(default_factory=list, max_length=32)
    mcp: list[str] = Field(default_factory=list, max_length=16)


def home():
    return Path(os.environ.get("NODAL_TEAM_HOME", Path.home() / ".nodal-team"))


def write(path, text):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as tmp:
        tmp.write(text)
    os.replace(tmp.name, path)


def profile(name):
    if not re.fullmatch(r"cli-[a-z0-9-]{1,48}", name):
        raise ValueError("Unknown agent")
    return home() / (name + ".json")


def catalog():
    return {p.stem: json.loads(p.read_text()) for p in home().glob("cli-*.json")}


def document(name):
    p = profile(name)
    cfg = json.loads(p.read_text())
    instructions = Path(cfg["instructions"]).read_text(encoding="utf-8")
    return dict(name=name, instructions=instructions, settings=cfg["settings"], options={k: list(v) for k, v in cfg["options"].items()},
                revision=hashlib.sha256((p.read_text() + instructions).encode()).hexdigest())


def load_resources(config: Path | None, adapter: str):
    options = {"skills": {}, "tools": [], "mcp": {}}
    if config is None:
        return options
    saved = json.loads(config.read_text(encoding="utf-8"))
    if not isinstance(saved, dict) or not saved.keys() <= options.keys():
        raise ValueError("Choose a resources file with skills, tools, and mcp entries.")
    options.update(saved)
    skills, tools, servers = options["skills"], options["tools"], options["mcp"]
    if (not isinstance(skills, dict) or not all(isinstance(path, str) for path in skills.values())
            or not isinstance(tools, list) or not all(isinstance(tool, str) for tool in tools)
            or not isinstance(servers, dict) or not all(isinstance(server, dict) for server in servers.values())):
        raise ValueError("Skills and MCP must be objects, and tools must be a list of names.")
    if adapter in {"codex", "antigravity"} and (servers or tools):
        raise ValueError("These adapters use CLI-managed tools and MCP.")
    if adapter == "ollama" and any(not isinstance(server.get("url"), str) for server in servers.values()):
        raise ValueError("Ollama MCP connections require a streamable HTTP URL.")
    options["skills"] = {key: str((config.parent / path).resolve(strict=True)) for key, path in skills.items()}
    return options


def create_local(name: str, model: str, instructions: str):
    """Create a Nodal-managed local profile with resources supplied by its host."""
    key = f"cli-{name}"
    destination = profile(key)
    settings = Settings(model=model).model_dump()
    if len(instructions) > 32000:
        raise ValueError("Instructions must be under 32,001 characters.")
    if destination.exists():
        raise FileExistsError(key)
    resources_path = os.environ.get("NODAL_OLLAMA_RESOURCES")
    try:
        options = load_resources(Path(resources_path) if resources_path else None, "ollama")
    except (OSError, ValueError) as error:
        raise RuntimeError("The host’s Ollama resource file could not be loaded.") from error
    directory = home().resolve() / "managed" / key
    directory.mkdir(mode=0o700, parents=True)
    instruction_file = directory / "agent.md"
    try:
        write(instruction_file, instructions)
        write(destination, json.dumps(dict(adapter="ollama", executable=None, cwd=str(directory),
            instructions=str(instruction_file), settings=settings, options=options)))
    except OSError:
        instruction_file.unlink(missing_ok=True)
        directory.rmdir()
        raise
    return document(key)


def readiness(name):
    """Check the saved setup without sending a prompt or invoking tools."""
    from harness.ollama_harness import list_models

    cfg = json.loads(profile(name).read_text())
    issues = []
    try:
        Path(cfg["instructions"]).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        issues.append("The instruction file is missing or unreadable.")
    for skill in cfg["settings"]["skills"]:
        try:
            Path(cfg["options"]["skills"][skill]).read_text(encoding="utf-8")
        except (KeyError, OSError, UnicodeError):
            issues.append(f"The selected skill {skill} is missing or unreadable.")
    if cfg["adapter"] == "ollama":
        model = cfg["settings"]["model"]
        try:
            models = list_models()
            if model not in models and f"{model}:latest" not in models:
                issues.append(f"{model} is not installed in local Ollama.")
        except RuntimeError:
            issues.append("Start Ollama on the workflow host and check again.")
    else:
        if not shutil.which(cfg["executable"]):
            issues.append("The registered CLI executable is missing or cannot run.")
        if not Path(cfg["cwd"]).is_dir():
            issues.append("The agent’s working directory is missing.")
    return {"issues": issues, "adapter": cfg["adapter"]}


def change(name, data):
    previous = document(name)
    if data.get("revision") != previous["revision"]:
        raise ValueError("This agent changed. Reload before saving.")
    cfg = json.loads(profile(name).read_text())
    if set(data) == {"revision", "instructions"}:
        text = data["instructions"]
        if not isinstance(text, str) or len(text) > 32000:
            raise ValueError("Instructions must be under 32,001 characters.")
        write(Path(cfg["instructions"]), text)
    elif set(data) == {"revision", "settings"}:
        try:
            settings = Settings.model_validate(data["settings"]).model_dump()
        except ValidationError:
            raise ValueError("Check the model name and selections.") from None
        for key in ("skills", "mcp", "tools"):
            if not set(settings[key]) <= set(cfg["options"][key]):
                raise ValueError("Choose registered resources.")
        cfg["settings"] = settings
        write(profile(name), json.dumps(cfg, indent=2))
    else:
        raise ValueError("Choose instructions or settings to save.")
    return document(name)


async def invoke(name, message, notify):
    cfg = json.loads(profile(name).read_text())
    settings = cfg["settings"]
    instructions = Path(cfg["instructions"]).read_text()
    skills = {key: Path(cfg["options"]["skills"][key]).read_text() for key in settings["skills"]}
    servers = {key: cfg["options"]["mcp"][key] for key in settings["mcp"]}
    prompt = "\n\n".join([instructions, *skills.values(), message])
    if cfg["adapter"] == "ollama":
        from .ollama import answer
        return await answer(settings["model"], "\n\n".join([instructions, *skills.values()]),
                            message, servers, settings["tools"], notify)
    if cfg["adapter"] == "codex":
        args = ["exec", "--oss", "--local-provider", "ollama", "--sandbox", "read-only",
                "--skip-git-repo-check", "--model", settings["model"], "-"]
        stdin = prompt
    elif cfg["adapter"] == "antigravity":
        args = ["--model", settings["model"], "--print", prompt]
        stdin = ""
    elif cfg["adapter"] == "claude":
        args = ["-p", "--no-session-persistence", "--model", settings["model"],
                "--strict-mcp-config", "--mcp-config", json.dumps({"mcpServers": servers}),
                "--tools", ",".join(settings["tools"]), "--append-system-prompt",
                "\n\n".join([instructions, *skills.values()])]
        stdin = message
    else:
        args = []
        stdin = json.dumps(dict(prompt=message, instructions=instructions, model=settings["model"],
                                skills=skills, tools=settings["tools"], mcp=servers))
    proc = await asyncio.create_subprocess_exec(cfg["executable"], *args, cwd=cfg["cwd"],
                                               stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                               stderr=asyncio.subprocess.DEVNULL)
    try:
        async with asyncio.timeout(45):
            proc.stdin.write(stdin.encode())
            await proc.stdin.drain()
            proc.stdin.close()
            output = bytearray()
            while block := await proc.stdout.read(8192):
                output.extend(block)
                if len(output) > 64000:
                    raise ValueError("CLI reply exceeded the size limit")
            if await proc.wait() or not output.strip():
                raise ValueError("CLI returned no usable reply")
            return output.decode().strip()
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


def main():
    parser = argparse.ArgumentParser(description="Connect a trusted local agent to Nodal")
    parser.add_argument("name", help="Agent ID beginning with cli-")
    parser.add_argument("--executable")
    parser.add_argument("--instructions", required=True, type=Path)
    parser.add_argument("--adapter", choices=["claude", "codex", "antigravity", "ollama", "json"], required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--resources", type=Path, help="Approved tools, skill files and MCP servers as JSON")
    args = parser.parse_args()
    dest = profile(args.name)
    exe = shutil.which(args.executable) if args.executable else None
    if dest.exists() or (args.adapter != "ollama" and not exe) or not args.instructions.is_file():
        parser.error("Choose a new agent ID, installed executable and existing instruction file.")
    try:
        options = load_resources(args.resources, args.adapter)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    write(dest, json.dumps(dict(adapter=args.adapter, executable=str(Path(exe).resolve()) if exe else None,
                                instructions=str(args.instructions.resolve()), cwd=str(args.instructions.resolve().parent),
                                settings=Settings(model=args.model).model_dump(), options=options), indent=2))
    print(f"Registered {args.name}. Restart the workflow host.")


if __name__ == "__main__":
    main()
