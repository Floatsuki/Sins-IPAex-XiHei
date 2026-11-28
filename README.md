# Sins IPAex XiHei

A unified CJK TrueType font family (**SC**, **TC**, **JP**) in **Regular**, **SemiBold**, and **Bold** weights, provided in both **unhinted** and **hinted** editions.

## Release Packages

Releases are built via the manual GitHub Actions workflow ([`.github/workflows/release.yml`](.github/workflows/release.yml)) and published as 6 regional archives:

- `SinsIPAexXiHei-SC-unhinted-v<version>.zip` / `SinsIPAexXiHei-SC-hinted-v<version>.zip`
- `SinsIPAexXiHei-TC-unhinted-v<version>.zip` / `SinsIPAexXiHei-TC-hinted-v<version>.zip`
- `SinsIPAexXiHei-JP-unhinted-v<version>.zip` / `SinsIPAexXiHei-JP-hinted-v<version>.zip`

## Build

Place `LXGWNeoXiHeiPlus.ttf`, `LXGWXiHeiMN.ttf`, `ipaexg.ttf`, and optionally `ttfautohint.exe` in the repository root, then run:

```sh
uv sync --no-dev
uv run --no-sync python build_sins_fonts.py --version 1.0.0 --package
```

## Upstream Sources & License

This project and all generated fonts are derivative works redistributed under the **IPA Font License Agreement v1.0** (see [`LICENSE`](LICENSE) and <https://opensource.org/licenses/IPA/>):

- **IPAexGothic (IPAexゴシック)** — Information-technology Promotion Agency, Japan (IPA), 2003–2019 (<https://moji.or.jp/ipafont/ipaex00401/>), licensed under the **IPA Font License Agreement v1.0** (source for **JP**).
- **LXGW Neo XiHei (霞鹜新晰黑)** — LXGW (<https://github.com/lxgw/LxgwNeoXiHei>), derived from IPAexGothic and licensed under the **IPA Font License Agreement v1.0** (source for **SC**).
- **LXGW XiHei (霞鹜晰黑)** — LXGW (<https://github.com/lxgw/LxgwXiHei>), derived from IPAexGothic and licensed under the **IPA Font License Agreement v1.0** (source for **TC**).
