// Presses Edward's skin off the page's own thread, so a slow machine (the kitchen Pi) still answers a touch meanwhile.
import { pressSkin } from "./figure.js";

self.onmessage = ({ data }) => self.postMessage(pressSkin(data));
