// What a story is about, drawn: the names Edward picks from
// (backend/services/story_service.py ICONS), each to a lucide icon.

import {
  Baby, BookOpen, Briefcase, Calendar, Car, Clapperboard, Clock, CloudRain, Code, Coffee, Dumbbell, FileText, Gamepad2, Gift,
  GraduationCap, Heart, HeartPulse, Home, Image as Photo, KeyRound, LampDesk, Laptop, Lightbulb, Mail, Map as MapIcon, MessageCircle, Music,
  Newspaper, Package, Palette, PartyPopper, PawPrint, Phone, Pill, Plane, Ship, ShoppingBag, ShoppingBasket, Snowflake, Sparkles,
  Sprout, Sun, Tent, TrainFront, Trophy, Users, Utensils, Wallet, Wrench, type LucideIcon,
} from "lucide-react";

export const STORY_ICONS: Record<string, LucideIcon> = {
  chat: MessageCircle,
  home: Home,
  tent: Tent,
  plane: Plane,
  car: Car,
  train: TrainFront,
  boat: Ship,
  map: MapIcon,
  calendar: Calendar,
  clock: Clock,
  weather: CloudRain,
  sun: Sun,
  snow: Snowflake,
  food: Utensils,
  coffee: Coffee,
  groceries: ShoppingBasket,
  shopping: ShoppingBag,
  package: Package,
  gift: Gift,
  party: PartyPopper,
  paw: PawPrint,
  medicine: Pill,
  health: HeartPulse,
  fitness: Dumbbell,
  baby: Baby,
  people: Users,
  heart: Heart,
  work: Briefcase,
  school: GraduationCap,
  book: BookOpen,
  film: Clapperboard,
  music: Music,
  game: Gamepad2,
  trophy: Trophy,
  photo: Photo,
  art: Palette,
  phone: Phone,
  mail: Mail,
  money: Wallet,
  paper: FileText,
  key: KeyRound,
  computer: Laptop,
  code: Code,
  tools: Wrench,
  lamp: LampDesk,
  plant: Sprout,
  news: Newspaper,
  idea: Lightbulb,
  sparkles: Sparkles,
};

/** An icon this build has never heard of is still a story. */
export function storyIcon(name: string): LucideIcon {
  return STORY_ICONS[name] ?? Sparkles;
}
