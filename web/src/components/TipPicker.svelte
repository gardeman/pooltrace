<script lang="ts">
import { describeTip, pointFromTip, type Tip, tipFromPoint } from "../lib/tip";

let { tip, onchange }: { tip: Tip; onchange: (tip: Tip) => void } = $props();
const size = 112;
const centre = size / 2;
const radius = size / 2 - 8;
let dragging = $state(false);
let marker = $derived(pointFromTip(tip, centre, centre, radius));

function pick(event: PointerEvent): void {
  const rect = (event.currentTarget as SVGSVGElement).getBoundingClientRect();
  const x = ((event.clientX - rect.left) / rect.width) * size;
  const y = ((event.clientY - rect.top) / rect.height) * size;
  onchange(tipFromPoint(x, y, centre, centre, radius));
}
</script>

<div class="tip">
  <svg
    viewBox="0 0 {size} {size}"
    width={size}
    height={size}
    role="slider"
    tabindex="0"
    aria-label="Cue tip: up for follow, down for draw, sideways for side"
    aria-valuetext={describeTip(tip)}
    aria-valuenow={tip.follow}
    data-testid="tip-picker"
    onpointerdown={(event) => {
      dragging = true;
      (event.currentTarget as SVGSVGElement).setPointerCapture(event.pointerId);
      pick(event);
    }}
    onpointermove={(event) => dragging && pick(event)}
    onpointerup={() => (dragging = false)}
  >
    <circle cx={centre} cy={centre} r={radius} fill="#f4f4f0" />
    <line x1={centre} y1="8" x2={centre} y2={size - 8} stroke="#bbb" />
    <line x1="8" y1={centre} x2={size - 8} y2={centre} stroke="#bbb" />
    <circle cx={marker[0]} cy={marker[1]} r="9" fill="#2a6cff" stroke="#fff" stroke-width="2" />
  </svg>
  <span data-testid="tip-text">{describeTip(tip)}</span>
</div>

<style>
  .tip {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 4px;
    font-size: 13px;
  }
  svg {
    touch-action: none;
    cursor: pointer;
  }
</style>
