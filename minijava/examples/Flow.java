// switch, do-while and try/finally in all their exit paths

public class Flow {
    static int log;

    static int dense(int x) {                 // tableswitch
        switch (x) {
            case 0: return 10;
            case 1: return 11;
            case 2:
            case 3: return 23;
            case 5: return 15;
            default: return -1;
        }
    }

    static int sparse(int x) {                // lookupswitch, fall-through, break
        int r = 0;
        switch (x) {
            case 1000: r += 1;
            case -7: r += 2; break;
            case 'a': r = 97; break;
            case 100000: r = 5; break;
        }
        return r;
    }

    static int ret() {                        // value is saved before finally runs
        int v = 1;
        try {
            return v;
        } finally {
            v = 2;
            log += v;
        }
    }

    static int override() {                   // return in finally wins
        try {
            throw new RuntimeException("lost");
        } finally {
            return 7;
        }
    }

    static String caught(int x) {
        String s = "";
        try {
            try {
                if (x == 1) throw new IllegalStateException("one");
                if (x == 2) throw new ArithmeticException("two");
                s += "ok ";
            } catch (IllegalStateException e) {
                s += "caught " + e.getMessage() + " ";
                if (x == 1) throw new RuntimeException("again");
            } finally {
                s += "inner ";
            }
        } catch (RuntimeException e) {
            s += "outer " + e.getMessage();
        } finally {
            s += ".";
        }
        return s;
    }

    static int loops() {
        int n = 0;
        for (int i = 0; i < 10; i++) {
            try {
                if (i == 2) continue;
                if (i == 5) break;
                n += i;
            } finally {
                n += 100;
            }
        }
        return n;
    }

    static int finallyThrows() {
        int count = 0;
        try {
            try {
                return 1;                     // finally throws: must run once only
            } catch (IllegalStateException e) {
                return -100;                  // must not catch the finally's throw
            } finally {
                count++;
                throw new IllegalStateException("from finally " + count);
            }
        } catch (IllegalStateException e) {
            System.out.println(e.getMessage());
        }
        return count;
    }

    static int locked(Object o) {
        synchronized (o) {
            try {
                return 5;
            } finally {
                o.notifyAll();                // still holding the lock
                log += 1000;
            }
        }
    }

    static int shadow;

    static int scoped() {                     // finally sees the field, not the inner local
        shadow = 3;
        for (;;) {
            try {
                int shadow = 99;
                return shadow;
            } finally {
                shadow += 1;
                log = shadow;
            }
        }
    }

    static int ticks;

    static void spin() {                      // void method ending in an endless loop
        while (true) {
            ticks++;
            if (ticks > 3) return;
        }
    }

    static void spinLocked(Object o) {
        synchronized (o) {
            while (true) {
                ticks++;
                if (ticks > 6) return;
            }
        }
    }

    static int forever() {                    // do-while(true) needs no return after it
        int n = 0;
        do {
            n++;
            if (n == 4) return n;
        } while (true);
    }

    static int once(boolean again) {          // the condition is never reached
        do {
            return 11;
        } while (again);
    }

    static int many(int x) {                  // many copies of one finally share slots
        try {
            if (x == 0) return 0;
            if (x == 1) return 2;
            if (x == 2) return 4;
            if (x == 3) return 6;
            if (x == 4) return 8;
            if (x == 5) return 10;
            if (x == 6) return 12;
            if (x == 7) return 14;
            if (x == 8) return 16;
            if (x == 9) return 18;
            if (x == 10) return 20;
            if (x == 11) return 22;
            if (x == 12) return 24;
            if (x == 13) return 26;
            if (x == 14) return 28;
            if (x == 15) return 30;
            if (x == 16) return 32;
            if (x == 17) return 34;
            if (x == 18) return 36;
            if (x == 19) return 38;
            if (x == 20) return 40;
            if (x == 21) return 42;
            if (x == 22) return 44;
            if (x == 23) return 46;
            if (x == 24) return 48;
            if (x == 25) return 50;
            if (x == 26) return 52;
            if (x == 27) return 54;
            if (x == 28) return 56;
            if (x == 29) return 58;
            if (x == 30) return 60;
            if (x == 31) return 62;
            if (x == 32) return 64;
            if (x == 33) return 66;
            if (x == 34) return 68;
            if (x == 35) return 70;
            if (x == 36) return 72;
            if (x == 37) return 74;
            if (x == 38) return 76;
            if (x == 39) return 78;
            if (x == 40) return 80;
            if (x == 41) return 82;
            if (x == 42) return 84;
            if (x == 43) return 86;
            if (x == 44) return 88;
            if (x == 45) return 90;
            if (x == 46) return 92;
            if (x == 47) return 94;
            if (x == 48) return 96;
            if (x == 49) return 98;
            if (x == 50) return 100;
            if (x == 51) return 102;
            if (x == 52) return 104;
            if (x == 53) return 106;
            if (x == 54) return 108;
            if (x == 55) return 110;
            if (x == 56) return 112;
            if (x == 57) return 114;
            if (x == 58) return 116;
            if (x == 59) return 118;
            if (x == 60) return 120;
            if (x == 61) return 122;
            if (x == 62) return 124;
            if (x == 63) return 126;
            if (x == 64) return 128;
            if (x == 65) return 130;
            if (x == 66) return 132;
            if (x == 67) return 134;
            if (x == 68) return 136;
            if (x == 69) return 138;
            if (x == 70) return 140;
            if (x == 71) return 142;
            if (x == 72) return 144;
            if (x == 73) return 146;
            if (x == 74) return 148;
            if (x == 75) return 150;
            if (x == 76) return 152;
            if (x == 77) return 154;
            if (x == 78) return 156;
            if (x == 79) return 158;
            if (x == 80) return 160;
            if (x == 81) return 162;
            if (x == 82) return 164;
            if (x == 83) return 166;
            if (x == 84) return 168;
            if (x == 85) return 170;
            if (x == 86) return 172;
            if (x == 87) return 174;
            if (x == 88) return 176;
            if (x == 89) return 178;
            return -1;
        } finally {
            int a = x;
            int b = a + 1;
            int c = b + 1;
            log = c;
        }
    }

    public static void main(String[] args) {
        spin();
        spinLocked(new Object());
        System.out.println(ticks + " " + forever() + " " + once(true));
        System.out.println(many(7) + " " + many(89) + " " + many(500) + " log=" + log);
        log = 0;
        System.out.println(scoped() + " " + log);
        log = 0;
        String d = "";
        for (int i = -1; i < 7; i++) d += dense(i) + " ";
        System.out.println(d);
        System.out.println(sparse(1000) + " " + sparse(-7) + " " + sparse('a') + " " + sparse(100000) + " " + sparse(3));
        System.out.println(ret() + " log=" + log);
        System.out.println(override());
        for (int i = 0; i < 3; i++) System.out.println(caught(i));
        System.out.println(loops());
        System.out.println(finallyThrows());
        System.out.println(locked(new Object()) + " log=" + log);
        int k = 0;
        int sum = 0;
        do {
            k++;
            switch (k % 3) {
                case 0: continue;             // continues the do loop
                case 1: sum += 10; break;     // leaves the switch only
                default: sum += 1;
            }
        } while (k < 9);
        System.out.println("k=" + k + " sum=" + sum);
    }
}
