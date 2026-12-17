const assert = require('node:assert/strict')
const fromRepo = file => require(process.cwd() + '/projects/' + file)
const { PredictorStream } = fromRepo('pdf.js/src/core/predictor_stream.js')
const decoded = new Uint8Array(2)
PredictorStream.prototype.readBlockTiff.call({
  rowBytes: 2, bits: 1, colors: 1, bufferLength: 0,
  ensureBuffer: () => decoded, stream: { getBytes: () => Uint8Array.of(1, 0) }
})
assert.deepEqual([...decoded], [1, 255])
const { VariationProcessor } = fromRepo('opentype.js/src/variationprocessor.mjs')
const result = VariationProcessor.prototype.applyTupleVariationStore.call({
  getNormalizedCoords: () => [1], fvar: () => ({ axes: [{}] })
}, { headers: [{ peakTuple: [1], privatePoints: [], deltas: [2] }], sharedPoints: [] }, [10], {}, 'cvar')
assert.deepEqual(result, [12])
const { parseCacheControlHeader } = fromRepo('undici/lib/util/cache.js')
assert.deepEqual(parseCacheControlHeader('no-store=1'), { 'no-store': true })
assert.deepEqual(parseCacheControlHeader('max-age=9,max-age=3,min-fresh=1,min-fresh=4'), {'max-age':3,'min-fresh':4})
console.log('4 checks passed')
