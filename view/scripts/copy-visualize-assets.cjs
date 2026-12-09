/**
 * Copies browser assets that TypeScript does not emit into the visualizer
 * distribution directory. Every copy is verified before the build can succeed.
 */
const { copyFileSync, existsSync, statSync } = require("node:fs");
const path = require("node:path");

/** Browser assets required by the compiled visualizer. */
const ASSETS = [
  {
    source: path.resolve(__dirname, "..", "src", "styles.css"),
    destination: path.resolve(__dirname, "..", "dist", "styles.css"),
  },
];

/** Copy one asset and fail if the resulting destination is unusable. */
function copyAsset({ source, destination }) {
  if (!existsSync(source)) {
    throw new Error(`source asset is missing: ${source}`);
  }
  const destinationDir = path.dirname(destination);
  if (!existsSync(destinationDir)) {
    throw new Error(
      `destination directory does not exist (run the build first): ${destinationDir}`,
    );
  }
  copyFileSync(source, destination);
  if (!existsSync(destination) || statSync(destination).size === 0) {
    throw new Error(`destination asset is missing or empty: ${destination}`);
  }
}

function main() {
  for (const asset of ASSETS) copyAsset(asset);
  console.log(`copy-visualize-assets: copied ${ASSETS.length} asset`);
}

main();