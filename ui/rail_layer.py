"""Shared, map-revision scoped rail linework for both desktop renderers."""
def tracks(city):
    network = getattr(city,'rail_network',None)
    if not network:
        return ()
    cache = getattr(city,'_rail_layer',None)
    if cache is None or cache[0] is not network:
        colors = {shape:'#'+color for shape,_,color,_,_ in network['patterns']}
        layer = []
        seen = set()
        def append_run(run, color):
            if run:
                x,y,_ = zip(*run)
                layer.append((run,color,(min(x),min(y),max(x),max(y))))
        for i,points in enumerate(network['shapes']):
            color = colors.get(i,'#6b7280')
            run = []
            for a,b in zip(points,points[1:]):
                a,b = tuple(a) if len(a)==3 else (*a,0.),tuple(b) if len(b)==3 else (*b,0.)
                key = (color,min(a,b),max(a,b))
                if key in seen:
                    append_run(run,color)
                    run = []
                else:
                    seen.add(key)
                    if not run:
                        run.append(a)
                    run.append(b)
            append_run(run,color)
        city._rail_layer = network,layer
    return city._rail_layer[1]


def draw_tracks(view, tag):
    left,top,right,bottom = view.visible_world_bounds()
    for line,color,(x0,y0,x1,y1) in tracks(view.city_map):
        if x0<=right and x1>=left and y0<=bottom and y1>=top:
            style={'dash':(4,3)} if all(p[2]<-14 for p in line) else {}
            view.canvas.create_line(*view.world_points(*(p[:2] for p in line)),fill=color,width=3,tags=tag,**style)
    for _,name,x,y in view.city_map.rail_network['stations']:
        if left<=x<=right and top<=y<=bottom:
            sx,sy = view.world_to_screen((x,y))
            view.canvas.create_oval(sx-3,sy-3,sx+3,sy+3,fill='white',outline='#243545',tags=tag)
            view.canvas.create_text(sx+5,sy-6,anchor='sw',text=name,fill='#243545',tags=tag)


def draw_trains(view, rail, tag):
    from parking import oriented_rectangle
    left,top,right,bottom = view.visible_world_bounds()
    for p in rail.poses():
        if left-64<=p.x<=right+64 and top-64<=p.y<=bottom+64:
            corners = oriented_rectangle((p.x,p.y),(p.hx,p.hy),60,10)
            view.canvas.create_polygon(*view.world_points(*corners),fill=f'#{p.color:06x}',outline='white',tags=tag)
