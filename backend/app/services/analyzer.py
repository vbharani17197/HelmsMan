"""Repository Analyzer.

Hand-built detection engine (per the spec's "build the intelligence yourself"
constraint). Walks the project tree and infers everything the planner needs.
Returns a structured AnalysisResult plus a concise human summary.
"""
import json
import os
import re
from typing import List, Optional

from app.core.logging import get_logger
from app.schemas.core import AnalysisResult, DetectedDatabase

logger = get_logger("analyzer")

_IGNORE_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}
_ENV_REF = re.compile(r"(?:process\.env\.|os\.environ(?:\.get)?\(|getenv\()['\"]?([A-Z][A-Z0-9_]{2,})")


class RepositoryAnalyzer:
    def __init__(self, root: str):
        self.root = root
        self.files: List[str] = []
        self.rel_files: List[str] = []
        self._index()

    def _index(self) -> None:
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if d not in _IGNORE_DIRS]
            for f in filenames:
                full = os.path.join(dirpath, f)
                self.files.append(full)
                self.rel_files.append(os.path.relpath(full, self.root))

    def _has(self, *names: str) -> bool:
        base = {os.path.basename(f).lower() for f in self.rel_files}
        return any(n.lower() in base for n in names)

    def _read(self, name: str, limit: int = 20000) -> str:
        for f in self.files:
            if os.path.basename(f).lower() == name.lower():
                try:
                    with open(f, "r", encoding="utf-8", errors="ignore") as fh:
                        return fh.read(limit)
                except Exception:
                    return ""
        return ""

    # ---- detectors -------------------------------------------------------
    def detect_language(self) -> Optional[str]:
        exts = {}
        for f in self.rel_files:
            ext = os.path.splitext(f)[1].lower()
            exts[ext] = exts.get(ext, 0) + 1
        lang_map = {
            ".py": "Python", ".js": "JavaScript", ".ts": "TypeScript",
            ".tsx": "TypeScript", ".go": "Go", ".rb": "Ruby", ".java": "Java",
            ".php": "PHP", ".rs": "Rust", ".cs": "C#",
        }
        scored = {}
        for ext, count in exts.items():
            if ext in lang_map:
                scored[lang_map[ext]] = scored.get(lang_map[ext], 0) + count
        if not scored:
            return None
        return max(scored, key=scored.get)

    def detect_package_manager(self) -> Optional[str]:
        if self._has("package-lock.json"):
            return "npm"
        if self._has("yarn.lock"):
            return "yarn"
        if self._has("pnpm-lock.yaml"):
            return "pnpm"
        if self._has("poetry.lock"):
            return "poetry"
        if self._has("Pipfile.lock", "Pipfile"):
            return "pipenv"
        if self._has("requirements.txt"):
            return "pip"
        if self._has("go.mod"):
            return "go modules"
        if self._has("Gemfile"):
            return "bundler"
        if self._has("pom.xml"):
            return "maven"
        if self._has("build.gradle", "build.gradle.kts"):
            return "gradle"
        if self._has("Cargo.toml"):
            return "cargo"
        return None

    def detect_framework(self, language: Optional[str]) -> Optional[str]:
        pkg = self._read("package.json")
        if pkg:
            try:
                data = json.loads(pkg)
                deps = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
                for name, fw in [
                    ("next", "Next.js"), ("react", "React"), ("vue", "Vue"),
                    ("@angular/core", "Angular"), ("express", "Express"),
                    ("@nestjs/core", "NestJS"), ("svelte", "Svelte"),
                ]:
                    if name in deps:
                        return fw
            except Exception:
                pass
        reqs = (self._read("requirements.txt") + self._read("pyproject.toml")).lower()
        for needle, fw in [
            ("fastapi", "FastAPI"), ("django", "Django"), ("flask", "Flask"),
            ("aiohttp", "aiohttp"),
        ]:
            if needle in reqs:
                return fw
        if self._has("go.mod"):
            gomod = self._read("go.mod").lower()
            if "gin-gonic" in gomod:
                return "Gin"
        return None

    def detect_runtime(self, language: Optional[str]) -> Optional[str]:
        if language in ("JavaScript", "TypeScript"):
            return "Node.js"
        if language == "Python":
            return "CPython"
        if language == "Java":
            return "JVM"
        return language

    def detect_build_system(self, pm: Optional[str]) -> Optional[str]:
        if pm in ("maven", "gradle"):
            return pm
        if self._has("Makefile"):
            return "make"
        if self._has("package.json"):
            return "node build scripts"
        return None

    def detect_docker(self) -> tuple[bool, bool]:
        return self._has("Dockerfile"), self._has(
            "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"
        )

    def detect_databases(self) -> List[DetectedDatabase]:
        blob = (
            self._read("requirements.txt") + self._read("package.json")
            + self._read("docker-compose.yml") + self._read("pyproject.toml")
            + self._read(".env.example") + self._read("go.mod")
        ).lower()
        found = []
        sigs = {
            "postgres": ["postgres", "psycopg", "pg8000", "asyncpg"],
            "mysql": ["mysql", "mariadb", "pymysql"],
            "mongodb": ["mongo", "pymongo", "mongoose"],
            "redis": ["redis", "ioredis"],
            "sqlite": ["sqlite"],
        }
        for db, needles in sigs.items():
            for n in needles:
                if n in blob:
                    found.append(DetectedDatabase(kind=db, evidence=n))
                    break
        return found

    def detect_env_vars(self) -> List[str]:
        names = set()
        example = self._read(".env.example") + self._read(".env.sample")
        for line in example.splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                names.add(line.split("=", 1)[0].strip())
        # Scan code references too.
        for f in self.files[:500]:
            if os.path.splitext(f)[1].lower() in (".py", ".js", ".ts", ".tsx", ".go"):
                try:
                    with open(f, "r", encoding="utf-8", errors="ignore") as fh:
                        for m in _ENV_REF.finditer(fh.read(50000)):
                            names.add(m.group(1))
                except Exception:
                    pass
        return sorted(names)

    def detect_ports(self) -> List[int]:
        ports = set()
        blob = (
            self._read("Dockerfile") + self._read("docker-compose.yml")
            + self._read(".env.example")
        )
        for m in re.finditer(r"(?:EXPOSE|PORT[=:]?\s*|:)(\d{2,5})", blob):
            p = int(m.group(1))
            if 1 <= p <= 65535:
                ports.add(p)
        return sorted(ports)

    def infer_commands(self, language, framework, pm):
        install = build = start = None
        if pm in ("npm", "yarn", "pnpm"):
            install = f"{pm} install"
            build = f"{pm} run build"
            start = f"{pm} start"
        elif pm in ("pip", "pipenv", "poetry"):
            install = "pip install -r requirements.txt"
            if framework == "FastAPI":
                start = "uvicorn app.main:app --host 0.0.0.0 --port 8000"
            elif framework == "Django":
                start = "python manage.py runserver 0.0.0.0:8000"
            elif framework == "Flask":
                start = "flask run --host 0.0.0.0"
        elif pm == "go modules":
            build = "go build -o app ."
            start = "./app"
        return install, build, start

    # ---- orchestration ---------------------------------------------------
    def analyze(self) -> AnalysisResult:
        language = self.detect_language()
        pm = self.detect_package_manager()
        framework = self.detect_framework(language)
        has_docker, has_compose = self.detect_docker()
        install, build, start = self.infer_commands(language, framework, pm)

        databases = self.detect_databases()
        infra = []
        if has_compose:
            infra.append("docker-compose services")
        if any(d.kind == "redis" for d in databases):
            infra.append("redis")

        result = AnalysisResult(
            language=language,
            framework=framework,
            runtime=self.detect_runtime(language),
            build_system=self.detect_build_system(pm),
            package_manager=pm,
            has_dockerfile=has_docker,
            has_compose=has_compose,
            exposed_ports=self.detect_ports(),
            env_vars=self.detect_env_vars(),
            databases=databases,
            infrastructure=infra,
            install_cmd=install,
            build_cmd=build,
            start_cmd=start,
            structure={"file_count": len(self.rel_files)},
            confidence=self._confidence(language, framework, pm),
        )
        return result

    def _confidence(self, language, framework, pm) -> float:
        score = 0.0
        if language:
            score += 0.4
        if pm:
            score += 0.3
        if framework:
            score += 0.3
        return round(score, 2)


def summarize(result: AnalysisResult) -> str:
    """Concise execution summary — never internal reasoning."""
    parts = []
    if result.language:
        parts.append(f"{result.language} project")
    if result.framework:
        parts.append(f"using {result.framework}")
    if result.package_manager:
        parts.append(f"({result.package_manager})")
    if result.databases:
        parts.append("with " + ", ".join(d.kind for d in result.databases))
    if result.has_dockerfile:
        parts.append("• Dockerfile present")
    if result.has_compose:
        parts.append("• Compose present")
    if result.exposed_ports:
        parts.append("• ports " + ", ".join(map(str, result.exposed_ports)))
    return " ".join(parts) or "Project analyzed; limited signals detected."
