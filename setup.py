"""Bundle a source/metadata snapshot so installed MCP evidence never scans site-packages."""

from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py


class BuildWithEvidence(build_py):
    def run(self):
        super().run()
        sources = [
            Path(name)
            for name in ("pyproject.toml", "requirements-runtime.txt", "requirements-dev.txt")
        ]
        sources.extend(sorted(Path("app").glob("*.py")))
        for source in sources:
            target = Path(self.build_lib) / "app" / "evidence" / source
            target.parent.mkdir(parents=True, exist_ok=True)
            self.copy_file(str(source), str(target))


setup(cmdclass={"build_py": BuildWithEvidence})
