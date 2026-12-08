#!/usr/bin/env python3
"""Cuts the zoomed screenshot crops used by the Wrapped feature scenes from frontend/public.
Run with crop names to re-cut only those. Writes a review sheet to /tmp/crop-review.jpg."""
from PIL import Image, ImageDraw
import sys
P='/home/user/BetterStats/frontend/public/'
S=P+'screenshots/BetterStats Screenshots/'
N=S+'BetterStats 11June New Screenshots/'
So=S+'BetterSocials 11June New Screenshots/'
M=P+'marketing/modules/'
O='/home/user/BetterStats/brag-output/composition/assets/shots/'
# name: (src, box, out size). Cards are 740x540 (1.37), posts 560x560.
C=(1110,810)   # card output px (1.5x of 740x540)
Q=(840,840)    # post output
crops = {
 'z-kalamunda': (P+'screenshots/Kalamunda Dashboard.png', (150,100,1050,757), C),
 'z-leeming': (P+'screenshots/Leeming Dashboard.png', (150,100,1050,757), C),
 'z-profile-lt': (N+'Light Player Profile - Overseas Player.jpg', (205,170,1025,769), C),
 'z-statlab-lt': (N+'StatLab Longest 50+ streak.jpg', (230,110,1050,709), C),
 'z-select': (M+'betterselect-selection.jpg', (420,230,1240,829), C),
 'z-avail': (M+'betterselect-availability.jpg', (300,150,1120,749), C),
 'z-votes': (M+'betterselect-votes.jpg', (300,150,1120,749), C),
 'z-comms': (M+'betteradmin-comms.jpg', (300,120,1120,719), C),
 'z-payments': (M+'betterfees-player-payments.jpg', (300,180,1120,779), C),
 'z-diary-lt': (P+'screenshots/Club Diary.png', (220,60,1040,659), C),
 'p-event':       (P+'screenshots/Event Templates.png', (965,170,1695,900), Q),
 'p-wrap': (So+'BetterSelect Results 3.jpg', (470,60,1290,880), Q),
 'p-picker-lt':   (P+'screenshots/Canva.png', (260,150,1660,940), (1170,660)),
}
only = sys.argv[1:]
for k,(src,box,size) in crops.items():
    if only and k not in only: continue
    im=Image.open(src).convert('RGB').crop(box).resize(size, Image.LANCZOS)
    im.save(O+k+'.jpg', quality=88)
# review sheet
names=[k for k in crops if not only or k in only]
W=555; sheet=Image.new('RGB',(W*3, 440*((len(names)+2)//3)),'white'); d=ImageDraw.Draw(sheet)
for i,k in enumerate(names):
    im=Image.open(O+k+'.jpg'); im.thumbnail((W-10,410)); x=(i%3)*W; y=(i//3)*440
    sheet.paste(im,(x+5,y+22)); d.text((x+5,y+4),k,fill='black')
sheet.save('/tmp/crop-review.jpg',quality=85)
