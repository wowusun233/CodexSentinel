from PIL import Image, ImageDraw
im=Image.new('RGBA',(512,512))
d=ImageDraw.Draw(im)
d.rounded_rectangle((8,8,504,504),radius=122,fill='#101c24',outline='#355059',width=9)
d.polygon([(256,60),(414,121),(411,252),(397,304),(373,347),(335,389),(256,445),
           (177,389),(139,347),(115,304),(101,252),(98,121)],fill='#66e4c1')
line=[(148,249),(201,249),(234,176),(278,313),(311,239),(363,239)]
d.line(line,fill='#0a302c',width=29,joint='curve')
for x,y in line: d.ellipse((x-14,y-14,x+14,y+14),fill='#0a302c')
im.save('sentinel.ico',sizes=[(16,16),(20,20),(24,24),(32,32),(40,40),(48,48),(64,64),(128,128),(256,256)])
