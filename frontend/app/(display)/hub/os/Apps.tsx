"use client";

// Every app behind the dock, one chunk: HubOS starts the fetch as it runs, so
// home hydrates without them and the first tap still finds them here.

import type { AppId } from "./HubOS";
import { CalendarApp } from "./apps/CalendarApp";
import { ClockApp } from "./apps/ClockApp";
import { DoodleApp } from "./apps/DoodleApp";
import { EdwardApp } from "./apps/EdwardApp";
import { GroceriesApp } from "./apps/GroceriesApp";
import { PhotosApp } from "./apps/PhotosApp";
import { SettingsApp } from "./apps/SettingsApp";
import { TimersApp } from "./apps/TimersApp";
import { VideosApp } from "./apps/VideosApp";
import { WeatherApp } from "./apps/WeatherApp";

export function Apps({ app, today, onFrame, onDark }: { app: AppId; today: string; onFrame: () => void; onDark: () => void }) {
  switch (app) {
    case "calendar": return <CalendarApp today={today} />;
    case "clock": return <ClockApp today={today} />;
    case "timers": return <TimersApp />;
    case "youtube": return <VideosApp />;
    case "weather": return <WeatherApp />;
    case "photos": return <PhotosApp onFrame={onFrame} />;
    case "groceries": return <GroceriesApp />;
    case "draw": return <DoodleApp onFrame={onFrame} />;
    case "edward": return <EdwardApp />;
    case "settings": return <SettingsApp onFrame={onFrame} onDark={onDark} />;
  }
}
