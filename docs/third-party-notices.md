# Third-party software and attribution

The source-checkout workflow installs these dependencies separately; it does not bundle their distributions. Versions below are the tested constraints. Preserve the license notices included with each distribution if redistributing those dependencies.

| Dependency | Version | License |
|---|---:|---|
| Flask | 3.1.3 | BSD-3-Clause |
| Werkzeug | 3.1.9 | BSD-3-Clause |
| Jinja2 | 3.1.6 | BSD-3-Clause |
| MarkupSafe | 3.0.4 | BSD-3-Clause |
| ItsDangerous | 2.2.0 | BSD-3-Clause |
| Click | 8.5.1 | BSD-3-Clause |
| Blinker | 1.9.0 | MIT |

Python is distributed under the Python Software Foundation License; the standard-library SQLite module uses SQLite, whose core is public domain. `setuptools` is declared as a build requirement, although this project documents source-checkout execution rather than installed-wheel execution. The optional browser tests use an independently installed Chromium-compatible browser.

## Frontend asset provenance and publication review

The development record describes `building.svg` as a local vector based on the approved prototype's generated artwork. The preserved prototype constructs its fictional building artwork as inline SVG. The project owner confirms that the building illustration and generated prototype imagery were created with ChatGPT specifically for TerpKeys, and that TerpKeys branding was created specifically for the project through a ChatGPT/Codex-assisted workflow. These origin statements are owner-reported and have not been independently verified.

The TerpKeys brandmark is a text letter styled with CSS; interface symbols use text, CSS, and native controls. The application uses system font fallbacks, with no bundled or externally loaded font. The design record describes a Maryland-inspired palette and an Uber-inspired layout. The project owner confirms that Uber and Uber Eats were visual inspiration only, and that their source code, logos, and proprietary assets were not copied. The design brief states that no official UMD logos or lockups are used and that TerpKeys is independent of UMD. These owner confirmations are not an assertion of exclusive copyright or a legal conclusion.

The targeted source review found no separate third-party notices in the local application assets; that absence does not establish authorship or permission. No general project license is granted. Third-party components retain their respective licenses.
